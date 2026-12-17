# Tamil Nadu Registration & Revenue Portal Reference Summary

Collected via public, unauthenticated checks (no OTP, login, or CAPTCHA bypass).

## 1. Survey & Settlement Reference (`tnlandsurvey.tn.gov.in`)
- **Checked URL:** `https://tnlandsurvey.tn.gov.in/` (HTTP 200)
- **Publicly Downloaded Reference:**
  - `tnlandsurvey_settlement.pdf` from `https://tnlandsurvey.tn.gov.in/assets2/pdf/Settlement.pdf` (Tamil Nadu Survey & Settlement department structure, resurvey, and settlement framework).
- **Portal Findings:** Public announcement/map pages (`index.php/announcements`, `index.php/downloadMap`, `index.php/dilrmp`) link primarily to administrative PDFs (`state.pdf`, `district.pdf`, `region.pdf`, `Settlement.pdf`, `organization.pdf`, `rti-act.pdf`). Live village-level FMB sketches and Rural-Urban Correlation Statements redirect to `eservices.tn.gov.in` / `tamilnilam.tn.gov.in` login/OTP portals.

## 2. Registration Department Reference (`tnreginet.gov.in`)
- **Checked URL:** `https://tnreginet.gov.in/portal/` (HTTP 200)
- **Portal Findings:** No unauthenticated downloadable model Sale Deed / Partition Deed PDFs are hosted on the public portal landing page.
- **Gated Services (Not Bypassed):**
  - **View Encumbrance Certificate (EC):** Gated by image **CAPTCHA** (and citizen portal login for certified copies).
  - **Guideline Value / Stamp Duty Reference:** Interactive portal lookup; standard TN Sale Deed structure requires Executant/Claimant recitals, Consideration, Property Schedule (District, Taluk, Village, SRO, Survey/Subdivision No., Extent, N/S/E/W boundaries), and SRO registration endorsement.

## 3. Revenue e-Services Portal (`eservices.tn.gov.in`)
- **Checked URL:** `https://eservices.tn.gov.in/eservicesnew/home.html` (returned `HTTP 404 Not Found`; active flows sit behind `https://eservices.tn.gov.in/` mobile OTP / CAPTCHA gates).
- **Gated Services (Not Bypassed):**
  - Patta / Chitta Extract
  - A-Register / Adangal Extract
  - FMB Sketch (Rural / Natham) & TSLR Extract
