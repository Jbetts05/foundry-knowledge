"""Step 04: check the ontology that tells graph extraction what to look for.

    python scripts/04_ontology.py                                   # default: ontology/earnings-v1.jsonld
    python scripts/04_ontology.py --ontology ontology/my-v2.jsonld

No Azure calls. The script validates the JSON-LD against the limits Search enforces, prints it as
tables, shows which evaluation questions each relationship is meant to serve, and saves
artifacts/ontology.json for the explorer app. Step 05 sends exactly the compact string printed here.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import ontology, state  # noqa: E402
from lab.runlog import note, run, step  # noqa: E402

DEFAULT = state.ROOT / "ontology" / "earnings-v2.jsonld"

PURPOSE = {
    "worksFor": "Analyst firm and executive affiliation",
    "answeredQuestionFrom": "Executive-to-analyst Q&A pairings",
    "askedDuringPeriod": "Which reporting period an analyst asked a question in",
    "discussed": "Products and platforms discussed by speakers",
    "offers": "Products operated or sold by each organization",
    "reportedIn": "Product-to-reporting-segment mapping",
    "partnersWith": "Commercial, technology, and infrastructure partnerships",
    "acquired": "Acquisitions and wrong-premise checks",
    "competesWith": "Named competitors",
    "metricForProduct": "Financial metrics and guidance tied to a product",
    "metricForSegment": "Financial metrics and guidance tied to a segment",
    "metricForPeriod": "Fiscal period a reported metric or guidance applies to",
    "constraintReportedIn": "Call period in which a capacity constraint was reported",
    "expectedReliefPeriod": "Forecast period for capacity relief or supply-demand balance",
    "affectsProduct": "Cloud or AI product affected by a capacity constraint",
    "addressedBy": "Capital investments, leases, or operational actions addressing a constraint",
    "actionInPeriod": "Fiscal period a capacity investment or action applies to",
    "allocatesCapacityTo": "Competing workloads and priorities receiving new capacity",
    "jobTitle": "Distinguish executives from sell-side analysts",
    "calendarDate": "Map fiscal periods to calendar dates",
    "metricKind": "Separate reported actuals from forward guidance",
    "metricValue": "Reported figure or guidance range",
    "bottleneckCause": "Root cause behind a stated capacity constraint",
    "reliefOutlook": "Stated timeline for constraints or relief",
    "actionSummary": "Quantitative or operational summary of a capacity action",
}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ontology", type=Path, default=DEFAULT)
    args = p.parse_args()

    with run("04_ontology", f"Validate {args.ontology.name}"):
        step(f"Load and validate {args.ontology.relative_to(state.ROOT) if args.ontology.is_absolute() else args.ontology}")
        document, summary, compact = ontology.load(args.ontology)
        note("Passed: flat @graph, single @type per entry, declared domains and ranges, xsd literal ranges, "
             f"{len(document['@graph'])}/128 declarations, {summary['characters']:,}/65,536 characters.")

        step("Entity types (owl:Class) - the kinds of node extraction may create")
        for item in summary["classes"]:
            print(f"   {item['name']:<16} {item['comment']}")

        step("Relationships (owl:ObjectProperty) - edges between two entities")
        for item in summary["relationships"]:
            print(f"   ({item['domain']})-[{item['name']}]->({item['range']})")
            print(f"      why: {PURPOSE.get(item['name'], '-')}")

        step("Attributes (owl:DatatypeProperty) - literal values stored on an entity")
        for item in summary["attributes"]:
            print(f"   ({item['domain']}).{item['name']} : xsd:{item['range']}")
            print(f"      why: {PURPOSE.get(item['name'], '-')}")

        step("What Search receives as graphExtraction.ontology.value")
        note("A JSON *string*, not an object. Without a reprocessing cache it is fixed for the knowledge "
             "source's lifetime, so a new ontology means a new versioned source (see docs/walkthrough.md, step 04).")
        print("   " + compact[:300] + ("..." if len(compact) > 300 else ""))

        version = args.ontology.stem
        state.save_artifact("ontology", {"version": version, "file": args.ontology.name, "summary": summary,
                                         "purpose": PURPOSE, "document": document})
        print(f"\n   Saved artifacts/ontology.json ({version}).")


if __name__ == "__main__":
    main()
