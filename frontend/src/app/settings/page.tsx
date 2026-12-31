"use client";

import React, { useState } from "react";
import { Header } from "@/components/Header";
import { SettingsIcon, CheckIcon, ShieldCheckIcon, UserIcon, SlidersIcon } from "@/components/Icons";
import { ClinicianUser } from "@/types/medical";

export default function SettingsPage() {
  const [user, setUser] = useState<ClinicianUser>({
    name: "Dr. S. Mukherjee, MD",
    role: "Lead Chest Scan Doctor",
    department: "Lung Care Center",
    licenseId: "RAD-8820-ONC",
    badgeNumber: "HACK-2026-V1",
    isLoggedIn: true
  });

  const [saved, setSaved] = useState(false);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    setSaved(true);
    setTimeout(() => setSaved(false), 2500);
  };

  return (
    <>
      <Header 
        user={user} 
        onOpenAuth={() => {}} 
      />

      <main className="page-wrapper">
        <div className="section-header-title">
          <span>Settings</span>
          <span className="tag">Profile and viewing options</span>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
          {/* Clinician Profile Box */}
          <div className="studio-panel">
            <div className="panel-header">
              <span className="panel-title">
                <UserIcon size={16} />
                <span>Doctor profile</span>
              </span>
            </div>

            <form onSubmit={handleSave} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <label style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>DOCTOR NAME</label>
                <input 
                  type="text" 
                  value={user.name} 
                  onChange={(e) => setUser({ ...user, name: e.target.value })} 
                  style={{ background: "var(--bg-surface-elevated)", border: "1px solid var(--border-medium)", borderRadius: "var(--radius-sm)", padding: "10px 14px", fontSize: 13, color: "#fff" }} 
                />
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <label style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>LICENSE OR STAFF ID</label>
                <input 
                  type="text" 
                  value={user.licenseId} 
                  onChange={(e) => setUser({ ...user, licenseId: e.target.value })} 
                  style={{ background: "var(--bg-surface-elevated)", border: "1px solid var(--border-medium)", borderRadius: "var(--radius-sm)", padding: "10px 14px", fontSize: 13, color: "#fff", fontFamily: "var(--font-mono)" }} 
                />
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <label style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>DEPARTMENT</label>
                <input 
                  type="text" 
                  value={user.department} 
                  onChange={(e) => setUser({ ...user, department: e.target.value })} 
                  style={{ background: "var(--bg-surface-elevated)", border: "1px solid var(--border-medium)", borderRadius: "var(--radius-sm)", padding: "10px 14px", fontSize: 13, color: "#fff" }} 
                />
              </div>

              <button type="submit" className="btn-choose-file-blue" style={{ marginTop: 8, maxWidth: 240 }}>
                <CheckIcon size={16} />
                <span>{saved ? "Saved" : "Save profile"}</span>
              </button>
            </form>
          </div>

          {/* Model Weights & Safety Thresholds */}
          <div className="studio-panel">
            <div className="panel-header">
              <span className="panel-title">
                <SlidersIcon size={16} />
                <span>Safety and viewing options</span>
              </span>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ padding: 14, background: "rgba(29, 114, 254, 0.06)", border: "1px solid rgba(29, 114, 254, 0.2)", borderRadius: "var(--radius-md)", display: "flex", alignItems: "flex-start", gap: 12 }}>
                <ShieldCheckIcon size={20} style={{ color: "var(--accent-blue)", marginTop: 2, flexShrink: 0 }} />
                <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                  <span style={{ fontWeight: 700, fontSize: 13, color: "#fff" }}>Cancer-warning priority</span>
                  <p style={{ fontSize: 11, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                    The tool is set to avoid missing cancer. In the earlier 315-scan test, it caught 99.62% of cancer scans. This is not a promise for new scans.
                  </p>
                </div>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <label style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>DEFAULT SCAN VIEW</label>
                <select style={{ background: "var(--bg-surface-elevated)", border: "1px solid var(--border-medium)", borderRadius: "var(--radius-sm)", padding: "10px 14px", fontSize: 13, color: "#fff" }}>
                  <option value="lung">Lung view (best for air spaces)</option>
                  <option value="mediastinal">Soft-tissue view (best for center of chest)</option>
                  <option value="bone">Bone view (best for ribs and spine)</option>
                </select>
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <label style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>HOW MANY COPIES TO CHECK</label>
                <select style={{ background: "var(--bg-surface-elevated)", border: "1px solid var(--border-medium)", borderRadius: "var(--radius-sm)", padding: "10px 14px", fontSize: 13, color: "#fff" }}>
                  <option value="5">Check 5 slightly changed copies (recommended: 90.16% earlier test)</option>
                  <option value="1">Check 1 copy only (faster)</option>
                </select>
              </div>

              <details data-technical-details className="tech-details-box">
                <summary>Technical details</summary>
                <p style={{ margin: "6px 0 0 0", fontSize: 11, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                  Lung window (-600 HU / 1500 W), Mediastinal window (40 HU / 400 W), Bone window (400 HU / 1800 W). 5-view Test-Time Augmentation (TTA) and Bayesian class-prior reweighting were used in the earlier benchmark.
                </p>
              </details>
            </div>
          </div>
        </div>
      </main>
    </>
  );
}
