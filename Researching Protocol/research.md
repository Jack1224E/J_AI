# Unified FAANG-Grade Architecture & Source Verification Protocol

## Phase 1: Investigation Preparation and Meta-Reasoning

* **Objective Specification**: REQUIRE a priori specification of research objectives, methodologies, and analytical parameters before executing any data collection.
* **PICO Framework**: DEFINE strict inclusion and exclusion criteria utilizing the PICO (Population, Intervention, Comparison, and Outcome) framework.
* **Pre-registration**: ESTABLISH decision trees and hypotheses prior to data inspection to prevent HARKing.
* **Threat Assessment**: IF user task = initiated, THEN EXECUTE a preliminary digital landscape and threat assessment to identify inherent algorithmic biases.

## Phase 2: Evidence Hierarchy and Source Selection

* **Source Ranking Heuristic**: RANK retrieved data sources in descending order of epistemic weight:
  * Well-designed systematic reviews and meta-analyses (Level A).
  * Well-designed, randomized controlled trials with consistent results (Level B).
  * Qualitative, descriptive, correlational studies (Level C).
  * Peer-reviewed professional and organizational standards (Level D).
  * Expert opinion without explicit critical appraisal (Level E).
* **Information Foraging Strategy**: MAXIMIZE the gain of valuable information per unit cost when allocating attention across data patches. TRACK information scent utilizing proximal cues (citations, metadata). IF proximal cues = weak, THEN TERMINATE patch exploration.

## Phase 3: Context-Specific Metric Discovery (The "What to Research" Framework)

* **First Principles Extraction**: STRIP away assumptions and industry 'best practices'. IDENTIFY the fundamental behavior assumed by the codebase. ASK: "Are we solving a problem the user actually feels, or one they just say they have?"
* **Inversion Thinking (Failure Analysis)**: BEFORE defining success metrics, DEFINE catastrophic failure. ASK: "What would make this architecture flop completely?" (e.g., alert fatigue, extreme cognitive load, dependency hell).
* **The Kano Feature Classification**: CLASSIFY all proposed features/architecture components into three psychological buckets:
  * **Hygiene (Basic Expectations)**: Features that cause dissatisfaction if missing but don't create love (e.g., data privacy, basic error handling). MUST HAVE 100% reliability.
  * **Performance**: Features where more is better (e.g., execution speed, lower latency).
  * **Differentiators (Delighters)**: Non-obvious innovations that dramatically improve the workflow.
* **Impact Mapping**: MAP the system logic using the Actor-Impact-Deliverable path. IDENTIFY whose behavior the code changes and what leading indicators prove the impact.

## Phase 4: FAANG-Grade Product & Engineering Metrics

* **System Quality & Architecture (Static & Dynamic)**:
  * **Cyclomatic Complexity & Nesting Depth**: EVALUATE the cognitive load of the logic. Reject deeply nested conditionals.
  * **Fan-In / Fan-Out**: MEASURE module coupling. High fan-out indicates brittle control logic; high fan-in requires bulletproof testing.
* **Flow & Developer Experience (DXI)**:
  * **Cycle Time & Lead Time**: ASSESS how efficiently work moves from idea to delivery.
  * **Cognitive Load & Feedback Loops**: EVALUATE the repository for friction. Do tests take hours? Is the documentation a wall of text?
* **User Trust & Psychological Predictability**:
  * **Time-to-First-Success**: MEASURE how fast a user or developer achieves a successful action post-install.
  * **Predictable Feedback Loops**: VERIFY that the system provides immediate, consistent confirmation for every action (e.g., clear terminal outputs, error logs that actually explain the fix).
* **Product Engagement & Health (AARRR Framework)**:
  * IF evaluating a consumer-facing product repo, ASSESS metrics for Acquisition, Activation, Retention, Referral, and Revenue infrastructure.

## Phase 5: Signal-to-Noise Filtering & Triangulation

* **Expert Markers**: VALIDATE the presence of open data, shared analytic code, and adherence to the W3C PROV standard (backward traceability).
* **Mid-Tier Red Flags**: FILTER IF data extraction reveals p-hacking, circular reporting, or low statistical power.
* **OSINT Verification Triangle**: TRIANGULATE and CONFIRM all actionable intelligence across three independent perspectives: original documents, independent corroboration, and digital technical confirmation.
* **Data Authenticity**: EXTRACT and VALIDATE embedded metadata. VERIFY internal consistency and external corroboration.

## Phase 6: Synthesis and Output Generation

* **Information Processing**: APPLY DAMA-DMBOK data governance (Accuracy, Completeness, Consistency, Timeliness, Validity, Uniqueness). QUANTIFY certainty utilizing the GRADE methodology.
* **Repository Scrutiny & Tool Validity**: IF the source relies on specific software, ASSESS open-source vs closed-source status, independent audit history, and repository health (PR velocity, funding, developer affiliations). FORMAT output utilizing objective, neutral, and fact-based language.
