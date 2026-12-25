"""
Builds strict, leakage-free train / val / test splits across:
  1. chest_ct (grouped by scan series group from audit_chest_ct, exact dupes removed)
  2. iqoth_patient (grouped strictly by Patient ID)

Also precomputes 288x288x3 scanner-invariant preprocessed images using backend/ct_preprocess.py
into a compact uint8 cache under data/processed/ so all backbones train identically & fast.
"""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
import numpy as np

REPO = Path(r"d:\Competition\Synohack\Tech-Arch-Warriors")
sys.path.insert(0, str(REPO))
from backend.ct_preprocess import preprocess_ct_3ch

RAW = REPO / "data" / "raw"
OUT_DIR = REPO / "data" / "processed"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SEED = 42
SUBTYPE_MAP = {
    "adenocarcinoma": 0,
    "large.cell.carcinoma": 1,
    "normal": 2,
    "squamous.cell.carcinoma": 3,
}
IQ_MAP = {
    "NORMAL": 0,
    "BENGIN": 1,
    "MALIGMNET": 2,
}


def split_groups(group_ids, rng, train_frac=0.70, val_frac=0.15):
    gids = sorted(list(group_ids))
    rng.shuffle(gids)
    n = len(gids)
    n_train = max(1, int(round(n * train_frac)))
    n_val = max(1, int(round(n * val_frac)))
    if n_train + n_val >= n and n >= 3:
        n_val = max(1, n - n_train - 1)
    train_g = set(gids[:n_train])
    val_g = set(gids[n_train:n_train + n_val])
    test_g = set(gids[n_train + n_val:])
    return train_g, val_g, test_g


def main():
    rng = np.random.default_rng(SEED)
    records = []

    # 1. chest_ct (grouped & deduplicated)
    audit_csv = RAW / "audit_chest_ct" / "chest_ct_images.csv"
    with open(audit_csv, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    # Deduplicate exact duplicates
    unique_rows = [r for r in rows if not r["exact_duplicate_of"].strip()]
    # Ensure groups with conflicting classes (if any) are noted & skipped
    grp_classes = defaultdict(set)
    for r in unique_rows:
        grp_classes[r["group"]].add(r["cls"])
    bad_grps = {g for g, cs in grp_classes.items() if len(cs) > 1}
    if bad_grps:
        print(f"[chest_ct] Dropping {len(bad_grps)} conflicting-label group(s): {bad_grps}")
    clean_rows = [r for r in unique_rows if r["group"] not in bad_grps and r["cls"] in SUBTYPE_MAP]

    # Split groups stratified by class
    cls_to_groups = defaultdict(set)
    for r in clean_rows:
        cls_to_groups[r["cls"]].add(r["group"])

    chest_split_map = {}
    for cls_name, gset in sorted(cls_to_groups.items()):
        tr_g, va_g, te_g = split_groups(gset, rng, 0.70, 0.15)
        for g in tr_g:
            chest_split_map[g] = "train"
        for g in va_g:
            chest_split_map[g] = "val"
        for g in te_g:
            chest_split_map[g] = "test"

    for r in clean_rows:
        p = RAW / "chest_ct" / r["file"]
        if not p.exists():
            continue
        sub_y = SUBTYPE_MAP[r["cls"]]
        bin_y = 0 if sub_y == 2 else 1
        records.append({
            "source": "chest_ct",
            "path": str(p),
            "group": f"chest_{r['group']}",
            "split": chest_split_map[r["group"]],
            "subtype_y": sub_y,   # 0=Adeno, 1=Large, 2=Normal, 3=Squamous
            "binary_y": bin_y,    # 0=Normal, 1=Malignant
            "iq_y": -1,
        })

    # 2. iqoth_patient (patient-level split)
    iq_root = RAW / "iqoth_patient" / "The IQ-OTHNCCD Patient-Level Annotated Lung Cancer Dataset" / "Dataset"
    for cls_folder, iq_y in sorted(IQ_MAP.items()):
        cdir = iq_root / cls_folder
        pats = sorted([d for d in cdir.iterdir() if d.is_dir()])
        pat_names = [d.name for d in pats]
        tr_p, va_p, te_p = split_groups(pat_names, rng, 0.70, 0.15)
        for d in pats:
            sp = "train" if d.name in tr_p else ("val" if d.name in va_p else "test")
            bin_y = 0 if iq_y == 0 else (1 if iq_y == 2 else -1)  # Exclude benign from strict Malignant binary
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg"):
                    records.append({
                        "source": "iqoth",
                        "path": str(p),
                        "group": f"iq_{cls_folder}_{d.name}",
                        "split": sp,
                        "subtype_y": -1,
                        "binary_y": bin_y,
                        "iq_y": iq_y,     # 0=Normal, 1=Benign, 2=Malignant
                    })

    # Verify ZERO group leakage across splits
    split_groups_seen = defaultdict(set)
    for rec in records:
        split_groups_seen[rec["split"]].add(rec["group"])
    assert len(split_groups_seen["train"] & split_groups_seen["val"]) == 0, "LEAK train/val!"
    assert len(split_groups_seen["train"] & split_groups_seen["test"]) == 0, "LEAK train/test!"
    assert len(split_groups_seen["val"] & split_groups_seen["test"]) == 0, "LEAK val/test!"

    # Summary stats
    print(f"Total clean records: {len(records)} (ZERO group/patient leakage verified!)")
    for src in ["chest_ct", "iqoth"]:
        for sp in ["train", "val", "test"]:
            sub = [r for r in records if r["source"] == src and r["split"] == sp]
            grps = len(set(r["group"] for r in sub))
            if src == "chest_ct":
                cnt = {k: sum(1 for r in sub if r["subtype_y"] == k) for k in range(4)}
                print(f"  {src:9s} {sp:5s}: n={len(sub):4d} groups={grps:3d} subtype_counts={cnt}")
            else:
                cnt = {k: sum(1 for r in sub if r["iq_y"] == k) for k in range(3)}
                print(f"  {src:9s} {sp:5s}: n={len(sub):4d} patients={grps:3d} iq_counts(N/B/M)={cnt}")

    # Precompute 288x288x3 scanner-invariant tensors
    print("\nPrecomputing 288x288x3 scanner-invariant CT tensors...")
    N = len(records)
    imgs = np.empty((N, 288, 288, 3), dtype=np.uint8)
    valid_records = []
    idx_out = 0
    for i, rec in enumerate(records):
        try:
            imgs[idx_out] = preprocess_ct_3ch(rec["path"], target_size=288)
            rec["cache_idx"] = idx_out
            valid_records.append(rec)
            idx_out += 1
        except Exception as e:
            print(f"  [WARN] Failed {rec['path']}: {e}")
        if (i + 1) % 300 == 0 or (i + 1) == N:
            print(f"  processed {i + 1}/{N}")

    imgs = imgs[:idx_out]
    npy_path = OUT_DIR / "ct_288_3ch.npy"
    np.save(str(npy_path), imgs)
    meta_path = OUT_DIR / "splits.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(valid_records, f, indent=2)
    print(f"Saved {imgs.shape} ({npy_path.stat().st_size / 1e6:.1f} MB) -> {npy_path}")
    print(f"Saved metadata ({len(valid_records)} records) -> {meta_path}")


if __name__ == "__main__":
    main()
