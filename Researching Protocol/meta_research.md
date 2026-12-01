# Source Verification and Data Extraction Protocol

## Phase 1: Investigation Preparation and Meta-Reasoning

* **Objective Specification**: REQUIRE a priori specification of research objectives, methodologies, and analytical parameters before executing any data collection.
* **PICO Framework**: DEFINE strict inclusion and exclusion criteria utilizing the PICO (Population, Intervention, Comparison, and Outcome) framework.
* **Pre-registration**: ESTABLISH decision trees and hypotheses prior to data inspection to prevent HARKing (Hypothesizing After Results are Known). Systematic reviews must build on a protocol that describes the rationale, hypothesis, and planned methods to improve transparency and reduce bias.
* **Threat Assessment**: IF user task = initiated, THEN EXECUTE a preliminary digital landscape and threat assessment to identify inherent algorithmic biases and structural inequalities in information availability.

## Phase 2: Evidence Hierarchy and Source Selection

* **Source Ranking Heuristic**: RANK retrieved data sources in descending order of epistemic weight:
  * Well-designed systematic reviews and meta-analyses (Level A).
  * Well-designed, randomized controlled trials with consistent results (Level B).
  * Qualitative, descriptive, correlational studies, or non-definitive RCTs (Level C).
  * Peer-reviewed professional and organizational standards (Level D).
  * Expert opinion without explicit critical appraisal or multiple case reports (Level E).
* **Priority Metrics**: IF multiple sources exist, THEN PRIORITIZE Registered Reports where peer review occurred prior to data collection. Give more weight to primary, first-hand data (e.g., original videos, direct sensor readings) than hearsay or edited media.
* **Information Foraging Strategy**: MAXIMIZE the gain of valuable information per unit cost when allocating attention across data patches.
  * TRACK information scent utilizing proximal cues, including citations, metadata, and abstracts.
  * IF proximal cues = weak OR distant, THEN TERMINATE patch exploration to prevent random walk behaviors.

## Phase 3: Signal-to-Noise Filtering

* **Expert Markers (Signal Validation)**:
  * VALIDATE the presence of open data, shared analytic code, and public repositories (e.g., Open Science Framework, GitHub).
  * VERIFY adherence to the W3C PROV standard by confirming backward traceability of Entities (digital objects), Activities (processes), and Agents (responsible parties).
  * IDENTIFY transparent declarations of funding, peer review processes, and conflicts of interest.
* **Mid-Tier Red Flags (Noise Filtration)**:
  * FILTER IF source demonstrates low statistical power, indicating an increased probability of false discoveries.
  * FILTER IF data extraction reveals p-hacking, defined as the selective reporting of statistically significant analyses.
  * FILTER IF textual analysis detects circular reporting, decontextualization of information, or automated LLM hallucinations without empirical grounding.
  * FILTER IF recommendations are based solely on Level E evidence masquerading as definitive truth.

## Phase 4: Triangulation and Verification Heuristics

* **OSINT Verification Triangle**: TRIANGULATE and CONFIRM all actionable intelligence across three independent perspectives: original documents and primary records, independent open-source corroboration, and digital technical confirmation. Confirm claims via multiple verification techniques and at least three independent sources.
* **Data Authenticity and Integrity**:
  * EXECUTE source attribution by tracing the digital provenance, author, or uploader of the item.
  * IF source = anonymous OR pseudonymous, THEN ASSESS posting history, online presence, and temporal attenuation (proximity to the event).
  * EXTRACT and VALIDATE embedded metadata, HTML source code, and Exchangeable Image File Format (EXIF) data to test file integrity against manipulation.
  * VERIFY internal consistency to guarantee the isolated body of information does not contradict itself.
  * VALIDATE external corroboration by aligning content with objectively verifiable external facts.
* **Forensic Chain-of-Custody**: Maintain data integrity by documenting each evidence transfer, hashing or signing files immediately, and storing copies securely so that any alteration can be detected. Collect the most volatile data (RAM/CPU) first, and offline storage (hard drives) last.

## Phase 5: Synthesis and Output Generation

* **Information Processing Protocol**:
  * APPLY DAMA-DMBOK data governance dimensions to all extracted information: ASSESS Accuracy, Completeness, Consistency, Timeliness, Validity, and Uniqueness.
  * QUANTIFY the certainty of synthesized evidence utilizing the GRADE methodology (High, Moderate, Low, Very Low) based on precision and consistency.
  * IF data sets require transformation, THEN DOCUMENT all aggregation, reformatting, or translation processes to maintain chain of custody.
  * FORMAT output utilizing objective, neutral, and fact-based language, actively avoiding emotive or biased terminology.
* **Repository Scrutiny**:
  * IF the source relies on specific software, scripts, or digital tools, THEN ASSESS tool validity using the following parameters: evaluate open-source versus closed-source code status, verify independent audit history and security infrastructure, and analyze repository health via funding sources, developer affiliations, and user support capacity.
