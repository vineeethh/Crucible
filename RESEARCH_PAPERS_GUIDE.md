# Comprehensive Research & Publication Retrieval Guide for Crucible

> **Purpose:** This document is an exhaustive research guide and context specification designed for an AI model (e.g., Perplexity Pro, Google Scholar Agent, Claude, or custom scrapers) to discover, verify, and summarize **100% authentic, peer-reviewed research papers** strictly relevant to **Crucible**.

---

## 1. Project Overview & Technical Architecture

### 1.1 Core Mission
**Crucible** is an open-source evaluation and reliability platform for LLM agents. Its bounded reference workload is an autonomous, self-correcting **data-analysis agent** that answers natural language questions over uploaded tabular datasets (CSV/Parquet) by generating and executing Python code. 

Crucible operates under a foundational principle:
> *"A language-model agent should be trusted only to the degree that its behavior is measured, reproducible, observable, bounded, and independently checked."*

### 1.2 The Four Isolated Architectural Planes
Crucible enforces strict plane separation so that analytics or evaluation delays never degrade real-time serving:

```mermaid
flowchart TB
    subgraph Serving["1. Serving Plane (Durable State-Machine Agent Graph)"]
        API[API & Auth Boundary] --> Agent[Agent Graph: Profile → Route → Plan → Code → Execute → Observe → Repair → Verify → Synthesize]
    end

    subgraph Sandbox["2. Execution Plane (Untrusted Sandbox Boundary)"]
        Agent --> MicroVM[MicroVM / Docker Container: cgroups, seccomp, no network egress]
    end

    subgraph Eval["3. Evaluation Plane (Async & Evidence-Preserving)"]
        Cases[Versioned Cases & Gold Oracles] --> Harness[Offline Evaluation Runner]
        Harness --> Gate[Paired-Bootstrap Confidence Interval Regression Gate]
    end

    subgraph Obs["4. Observability & Governance Plane"]
        Agent --> Redaction[Redaction Boundary: Filter PII & Secrets]
        Redaction --> Telemetry[OpenTelemetry / Langfuse Traces & Provenance DAG]
        Agent --> HumanReview[Human-in-the-Loop Review Queue]
    end
```

---

## 2. The Four Target Research Categories

When searching for publications, papers must fall into one of the following four primary categories and address the specific mechanisms listed below:

---

### Category A: LLM Data-Analysis Agents, Code Generation & Oracle Benchmarks
* **Core Problem:** LLMs often hallucinate calculations or produce fragile code when manipulating structured data. Surface-level text-matching metrics (BLEU, ROUGE) are useless for data science.
* **Key Mechanisms in Crucible:**
  * Multi-turn code generation (Pandas, NumPy, Polars).
  * Automated data profiling (schema extraction, null counts, distribution summaries).
  * Deterministic ground-truth reference calculators (independent Python oracles).
  * Behavioral abstention (refusing to answer / flagging ambiguity rather than fabricating values).
* **What to Look for in Papers:**
  * Benchmarks measuring execution correctness of tabular data tasks.
  * Multi-step planning, tool-use execution, and state-machine agent graphs.
  * Oracles comparing exact scalars, floating-point numbers with tolerance (`abs_tol`, `rel_tol`), and keyed tables (`result_set_match`).

---

### Category B: Sandboxing, Container Isolation & Security of AI-Generated Code
* **Core Problem:** Executing model-generated Python code on a server is inherently hostile (threat of remote code execution, host file system traversal, Denial of Service, resource exhaustion, or network data exfiltration).
* **Key Mechanisms in Crucible:**
  * Production MicroVM isolation (Firecracker / E2B architecture) and hardened local Docker runners.
  * Complete network isolation (no egress).
  * Non-root user execution, memory/CPU quotas via Linux cgroups, and system-call filtering via seccomp.
  * Fresh, ephemeral sandbox instances per execution attempt.
* **What to Look for in Papers:**
  * Security analysis of Python code interpreter sandboxes.
  * MicroVM virtualization (Firecracker, Kata Containers, gVisor) vs. standard container isolation.
  * Containment breach testing, system call interception, and defenses against indirect prompt injection embedded in CSV/JSON data.

---

### Category C: Statistical Regression Testing & Quality Gates in CI/CD (MLOps)
* **Core Problem:** LLMs are stochastic and non-deterministic. A simple average accuracy score can hide material degradations in critical sub-tasks or report false improvements due to random variance.
* **Key Mechanisms in Crucible:**
  * **Paired Bootstrap Confidence Intervals (95% CI):** Resampling paired differences ($\Delta = \text{candidate} - \text{baseline}$) across identical cases to verify if an improvement or degradation is statistically significant.
  * **Automated CI/CD Release Gates:** Hard blocking any build if the upper CI bound falls below a tolerance threshold ($-\delta$), or if any safety/policy check fails.
  * **Immutable Baseline Governance:** Pinned experiment manifests and versioned suites with SHA-256 hashed fixtures.
* **What to Look for in Papers:**
  * Statistical significance testing (bootstrap resampling, permutation tests) in ML/NLP evaluation.
  * Regression test selection, test slice prioritization, and continuous quality assurance pipelines.
  * Automated quality gates for LLM release decisions.

---

### Category D: Observability, Data Provenance, Privacy Redaction & Human-in-the-Loop Governance
* **Core Problem:** Production LLM systems are black boxes. They risk leaking sensitive customer data (PII) into third-party log aggregators, lack audit trails for calculated metrics, and lack structured escalation for edge cases.
* **Key Mechanisms in Crucible:**
  * **Redaction at the Trust Boundary:** Masking credentials, API keys, and sensitive dataset columns before telemetry leaves the private VPC for collectors (Langfuse/OpenTelemetry).
  * **End-to-End Data Provenance:** Cryptographic SHA-256 linking of raw datasets $\rightarrow$ generated scripts $\rightarrow$ execution traces $\rightarrow$ final synthesized answers.
  * **Calibrated Human Review:** Routing low-confidence or ambiguous outputs to a dedicated human review queue.
  * **Cost-Aware Routing & Exact Caching:** Multi-tier model routing (lightweight vs. frontier LLMs) and tenant-isolated caching to minimize cost without crossing organizational boundaries.
* **What to Look for in Papers:**
  * Distributed tracing, span schemas, and auditability in LLM agent pipelines.
  * Automated PII masking and privacy-preserving observability at network boundaries.
  * Human-in-the-loop AI interfaces, confidence-based review dispatching, and Cohen's Kappa ($\kappa$) calibration for secondary LLM judges.

---

## 3. Strict Publisher & Quality Constraints

To satisfy academic panel criteria, all candidate research papers **MUST** satisfy the following constraints:

1. **Approved Publishers:**
   * **IEEE** (IEEE Transactions on Software Engineering, IEEE TKDE, IEEE Access, IEEE Software, IEEE S&P).
   * **Elsevier** (Journal of Systems and Software, Information and Software Technology, Future Generation Computer Systems, Computers & Security).
   * **Springer** (Empirical Software Engineering, Software and Systems Modeling, Journal of Cloud Computing).
   * **Wiley** (Software: Practice and Experience, Security and Privacy, Statistical Analysis and Data Mining).
2. **Timeframe:** Recent publications (**2021 – 2026**).
3. **Authenticity Requirement:** Papers must be **real and verified** with a valid DOI, authentic author list, and exact journal/conference publication title.

---

## 4. Required Paper Extraction Schema

When summarizing each paper for the project report, the LLM must extract information into the following **6 standard dimensions**:

| Field | Description / Requirement |
| :--- | :--- |
| **1. Year of Publication** | Year the paper was officially published or presented (e.g., 2023, 2024). |
| **2. Title** | Full, exact academic title of the published paper. |
| **3. Publisher & Venue** | Exact publisher (IEEE / Elsevier / Springer / Wiley) and journal/conference name. |
| **4. Methodology Used** | Technical design: algorithms, state machines, sandbox architectures, statistical tests, or evaluation harnesses proposed. |
| **5. Limitations** | Explicit technical drawbacks, failure modes, scalability bottlenecks, or threat boundaries noted by the authors. |
| **6. Results & Accuracy** | Concrete quantitative and empirical metrics (e.g., pass@1 rates, execution speedups, error reduction percentages, confidence intervals). |

---

## 5. Boolean Search Queries & Scraping Strings

Use the following search queries across academic search engines (Google Scholar, IEEE Xplore, ScienceDirect, SpringerLink, Wiley Online Library, Scopus, Perplexity):

### Category A: Agent Benchmarks & Tabular Code Synthesis
```text
("large language model" OR "LLM agent") AND ("data analysis" OR "tabular data" OR "code generation") AND ("benchmark" OR "ground truth" OR "evaluation harness") AND (publisher:"IEEE" OR publisher:"Elsevier" OR publisher:"Springer" OR publisher:"Wiley")
```

### Category B: Sandboxing & Secure Execution of AI Code
```text
("LLM" OR "code execution" OR "AI agent") AND ("sandbox" OR "container security" OR "microVM" OR "Firecracker" OR "isolation" OR "seccomp") AND (publisher:"IEEE" OR publisher:"Elsevier" OR publisher:"Springer" OR publisher:"Wiley")
```

### Category C: Statistical Regression Gates & MLOps Testing
```text
("regression testing" OR "statistical significance" OR "bootstrap confidence intervals" OR "quality gate") AND ("machine learning" OR "large language models" OR "MLOps") AND (publisher:"IEEE" OR publisher:"Elsevier" OR publisher:"Springer" OR publisher:"Wiley")
```

### Category D: Observability, Traceability, Redaction & Governance
```text
("data provenance" OR "traceability" OR "observability" OR "PII redaction" OR "human-in-the-loop") AND ("LLM" OR "AI governance" OR "auditability") AND (publisher:"IEEE" OR publisher:"Elsevier" OR publisher:"Springer" OR publisher:"Wiley")
```

---

## 6. Inclusion vs. Exclusion Filter for Automated Scrapers

```
                             [ Raw Search Result ]
                                       │
                Is the paper from IEEE, Elsevier, Springer, or Wiley?
                                ├── No ──> [ DISCARD ]
                                └── Yes
                                       │
                     Is it published between 2021 and 2026?
                                ├── No ──> [ DISCARD ]
                                └── Yes
                                       │
    Does it address Agent Architecture, Sandboxing, Statistical Eval, or Observability?
                                ├── No ──> [ DISCARD ]
                                └── Yes
                                       │
        Does it contain empirical evaluation, concrete metrics, or formal methodology?
      (Reject purely subjective opinion pieces or marketing whitepapers)
                                ├── No ──> [ DISCARD ]
                                └── Yes
                                       │
                       [ ACCEPT & EXTRACT INTO SCHEMA ]
```

---

## 7. Prompt Template for Claude / Perplexity

Copy and paste the following prompt directly into Claude or Perplexity along with this file:

```text
Please review the attached guide (RESEARCH_PAPERS_GUIDE.md) carefully. 

Find 20-30 authentic, verified, peer-reviewed research papers published between 2021 and 2026 strictly by IEEE, Elsevier, Springer, or Wiley that directly match the four categories described in the document.

For every single paper, populate the 6 required columns in a markdown table:
1. Year of Publication
2. Title
3. Publisher & Venue
4. Methodology Used
5. Limitations
6. Results Obtained & Accuracy Metrics

Ensure all papers are 100% real with exact matching titles and verifiable DOIs.
```
