# Plain-Language Glossary

One shared list of words used across **PulmoAI**. Code source of truth: [`frontend/src/content/glossary.ts`](../frontend/src/content/glossary.ts).

| Term (with technical term if needed) | Plain meaning | Where it appears |
| :--- | :--- | :--- |
| **PulmoAI** | This tool, which checks chest CT images for signs of lung cancer. | Site-wide navigation, headings, and reports |
| **CT slice** | A single flat, black-and-white X-ray picture cut across the chest. | Upload, viewer, help text, and report |
| **Scan check (gatekeeper)** | An automatic safety check that makes sure the uploaded image is a valid chest CT scan before reading it. | Upload errors, results status, and help drawer |
| **Group of three AI models (ensemble)** | Three separate computer programs look at the same scan and combine their answers. | Analysis details, architecture, and reports |
| **Confidence** | How strongly the computer leans toward its answer. A high number does not mean a certain medical answer. | Results card, confidence box, and report |
| **Malignant** | A finding that looks like cancer. Only a doctor and further tests can confirm this. | Results badge, cancer cards, and report |
| **Benign** | A spot that does not look like cancer. It still needs a doctor to check and follow up. | Benign nodule check and benchmarks |
| **Normal (healthy lung)** | No signs of lung cancer were seen in this image by the tool. A doctor must still review the scan. | Results badge, chart, and report |
| **Adenocarcinoma** | A common type of lung cancer that often grows near the outer edges of the lungs. | Results, sample scans, chart, and cancer guide |
| **Squamous cell carcinoma** | A type of lung cancer that often starts in the larger breathing tubes inside the chest. | Results, sample scans, chart, and cancer guide |
| **Large cell carcinoma** | A fast-growing type of lung cancer whose cells do not look like the other two main types. | Results, sample scans, chart, and cancer guide |
| **Nodule** | A small round spot seen on a lung scan. Many spots are not cancer, so doctors check them carefully. | Benign check and hero cards |
| **Highlight map (heatmap)** | A colored picture placed over the scan showing which spots affected the main model's score most. It does not outline a tumor. | Where the model looked panel and report |
| **Cancers found (sensitivity)** | Out of all real cancer scans in a test, how many the tool caught. | Hero metrics and test results |
| **Healthy scans recognized (specificity)** | Out of all real healthy scans in a test, how many the tool rightly marked as normal. | Test results |
| **Overall right answers (accuracy)** | The share of test scans where the tool picked the right label. | Hero metrics and test results |
| **When it says X, how often it is right (precision)** | Out of all scans the tool gave a label to, how many truly had that label. | Test results table |
| **Sorting score (AUC)** | A score from 0 to 1 showing how well the tool ranks one group above another. 0.5 is like flipping a coin; 1.0 is perfect. | Technical details in test results |
| **Balanced score (Macro F1)** | An average score across all groups that treats small and large groups equally. Higher is better, up to 100%. | Technical details in test results |
| **Five slightly changed copies (5-view TTA)** | The tool checks the same scan five times with small changes like a flip, zoom, and brightness shift, then averages the answers. | Technical details and how it works page |
| **Contrast boost (CLAHE)** | An image step that makes faint gray differences inside the lungs easier to see. | Viewer controls and how it works page |
| **Score honesty check (calibration)** | A check comparing how sure the tool says it is against how often it was actually right in past tests. | Technical details in reliability results |
| **Average confidence gap (ECE)** | The average gap between the tool's confidence and how often it was right. Closer to 0% is better. | Technical details in reliability results |
| **Chest scan doctor (radiologist)** | A doctor trained to read medical scans like CT images. | Results warnings, banners, and reports |
| **Tissue test (biopsy)** | A medical test where a doctor checks a tiny sample of tissue under a microscope to confirm cancer. | Cancer guide and report notes |
| **Possible results list (prediction set)** | A short list of lung groups that could still match this scan. More than one item means the tool could not narrow it down to one choice. | Results card, test results, and summary report |
| **Cutoff** | The score line where the tool switches between calling a scan healthy or cancer-like. Raising it misses more cancers; lowering it raises more false alarms. | Explore the cutoff panel, test results, and summary report |
| **Trade-off chart (ROC curve)** | A chart showing how catching more cancer scans trades off against wrongly flagging healthy scans as you move the cutoff. | Explore the cutoff panel and test results |
| **False alarm** | A healthy scan that the tool flagged as cancer-like. | Explore the cutoff panel and 1,000-scan example |
