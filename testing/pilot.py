import argparse
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from testing import pipeline
from testing.pipeline import LANGUAGES, BugStore, Corpus, Settings, median, parse_arm

ARMS = ("pooled", "native:php", "native:js", "native:ruby", "seed")
OUT_ROOT = Path("testing/data/pilot")
STATUSES = ("ok", "error", "timeout", "crash", "sanitizer")
RECORDS = "records.jsonl"
SUMMARY = "summary.json"
META = "meta.json"
TOP_CLASSES = 15
TOP_NAMES = 30


def percent(part, whole):
    return round(100.0 * part / whole, 1) if whole else None


def margin(part, whole):
    if not whole:
        return None
    share = part / whole
    return round(196.0 * math.sqrt(share * (1 - share) / whole), 1)


def lifted(records, language):
    return [(r, r["targets"][language]) for r in records if language in r["targets"]]


def failures(pairs, stage):
    return sum(1 for _, t in pairs if t["failure"] and t["failure"]["stage"] == stage)


def cell(records, language, mode=0):
    pairs = lifted(records, language)
    sources = [t for _, t in pairs if t["syntax_valid"] is not None]
    valid = [t for t in sources if t["syntax_valid"]]
    runs = [t["runs"][mode] for t in valid if len(t["runs"]) > mode]
    statuses = Counter(run["status"] for run in runs)
    classes = {run["error_class"] for run in runs if run["status"] == "error"}
    known = ("prepare", "lift", "measure")
    return {
        "candidates": len(records),
        "mutate_failures": sum(1 for r in records
                               if r["failure"] and r["failure"]["stage"] == "mutate"),
        "load_failures": sum(1 for r in records
                             if r["failure"] and r["failure"]["stage"] != "mutate"),
        "prepare_failures": failures(pairs, "prepare"),
        "lift_failures": failures(pairs, "lift"),
        "other_failures": sum(1 for _, t in pairs if t["failure"]
                              and t["failure"]["stage"] not in known[:2]),
        "lifted": len(sources),
        "syntax_valid": len(valid),
        "syntax_valid_percent": percent(len(valid), len(sources)),
        "runs": len(runs),
        "status": {name: statuses[name] for name in STATUSES},
        "status_percent": {name: percent(statuses[name], len(runs)) for name in STATUSES},
        "ok_margin": margin(statuses["ok"], len(runs)),
        "error_classes": len(classes),
        "median_bytes": median(t["stats"]["source_bytes"] for t in sources),
    }


def mix_of(record):
    count = sum(1 for amount in record["lineage"]["origins"].values() if amount)
    return ("no origin", "single origin", "two origins", "three origins")[count]


def by_group(records, key):
    groups = defaultdict(list)
    for record in records:
        if record["lineage"] and record["lineage"]["origins"]:
            groups[key(record)].append(record)
    return groups


def breakdown(records, key, order):
    groups = by_group(records, key)
    return [{"group": name, "target": language, **cell(groups[name], language)}
            for name in order if name in groups for language in LANGUAGES]


def target_language(record):
    return record["lineage"]["target"]["language"]


def arm_kind(record):
    return record["arm"].partition(":")[0]


def error_table(records, language, limit=TOP_CLASSES):
    counts = Counter()
    kinds = defaultdict(Counter)
    details = defaultdict(Counter)
    examples = {}
    for record, target in lifted(records, language):
        for run in target["runs"]:
            if run["status"] == "ok" or not target["syntax_valid"]:
                continue
            name = run["error_class"]
            counts[name] += 1
            kinds[name][arm_kind(record)] += 1
            if run["error_detail"]:
                details[name][run["error_detail"]] += 1
            held = examples.get(name)
            if held is None or target["stats"]["source_bytes"] < held[0]:
                examples[name] = (target["stats"]["source_bytes"], record["id"])
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    return {"distinct": len(counts), "total": sum(counts.values()),
            "rows": [{"class": name, "count": counts[name], "arms": dict(kinds[name]),
                      "details": details[name].most_common(3), "example": examples[name][1]}
                     for name in ranked[:limit]]}


def builtin_table(records):
    pairs = {}
    for record in records:
        for language, target in record["targets"].items():
            if not target["stats"] or "builtins" not in target["stats"]:
                continue
            for origin, entry in target["stats"]["builtins"]["by_origin"].items():
                held = pairs.setdefault((origin, language), [0, Counter()])
                held[0] += entry["rewritten"]
                held[1].update(entry["unmapped"])
    rows = []
    for origin in LANGUAGES:
        for language in LANGUAGES:
            if (origin, language) in pairs:
                rewritten, names = pairs[origin, language]
                missing = sum(names.values())
                ranked = sorted(names.items(), key=lambda pair: (-pair[1], pair[0]))
                rows.append({"origin": origin, "target": language, "rewritten": rewritten,
                             "unmapped": missing, "distinct_unmapped": len(names),
                             "coverage_percent": percent(rewritten, rewritten + missing),
                             "top": ranked[:TOP_NAMES]})
    return rows


def dialect_table(records):
    rows = []
    for language in LANGUAGES:
        fates = defaultdict(Counter)
        for _, target in lifted(records, language):
            for fate, kinds in ((target["stats"] or {}).get("dialect") or {}).items():
                fates[fate].update(kinds)
        rows.append({"target": language, **{
            fate: {"total": sum(fates[fate].values()), "top": fates[fate].most_common(5)}
            for fate in ("degraded", "pool", "null", "removed")}})
    return rows


def depth_table(records, arms):
    rows = []
    for arm in arms:
        chosen = [r for r in records if r["arm"] == arm]
        for language in LANGUAGES:
            found = [t["depth"] for _, t in lifted(chosen, language) if t["depth"]]
            usable = [d for d in found if d["status"] == "error" and d["statements"]]
            shares = [d["reached"] / d["statements"] for d in usable]
            rows.append({
                "arm": arm, "target": language, "error_runs": len(found), "measured": len(usable),
                "mean_percent": round(100 * sum(shares) / len(shares), 1) if shares else None,
                "median_percent": round(100 * median(shares), 1) if shares else None,
                "nothing_percent": percent(sum(1 for s in shares if s == 0), len(shares)),
                "last_statement_percent": percent(
                    sum(1 for d in usable if d["reached"] >= d["statements"] - 1), len(usable))})
    return rows


def failure_table(records):
    counts = Counter()
    examples = {}
    for record in records:
        found = [(record["failure"], None, record["bug"])]
        found += [(t["failure"], language, t["bug"]) for language, t in record["targets"].items()]
        for failure, language, path in found:
            if failure:
                message = pipeline.generic(failure["message"])
                key = (failure["stage"], language or "-", failure["type"], message)
                counts[key] += 1
                examples.setdefault(key, (record["id"], path))
    return [{"stage": k[0], "target": k[1], "type": k[2], "message": k[3], "count": n,
             "example": examples[k][0], "file": examples[k][1]} for k, n in counts.most_common()]


def syntax_table(records):
    return [{"id": record["id"], "arm": record["arm"], "target": language,
             "error_class": target["runs"][0]["error_class"],
             "error_detail": target["runs"][0]["error_detail"], "file": target["bug"]}
            for record in records for language, target in record["targets"].items()
            if target["syntax_valid"] is False]


def finding_table(records):
    return [{"id": record["id"], "target": language, "mode": run["mode"],
             "seed": record["lineage"]["target"], "mutated": record["arm"] != "seed",
             "original": (record["original"] or {}).get("status"), **run["finding"]}
            for record in records for language, target in record["targets"].items()
            for run in target["runs"] if run["finding"]]


def ablation(records):
    rows = []
    for language in LANGUAGES:
        pooled = [r for r in records if r["arm"] == "pooled"]
        native = [r for r in records if r["arm"] == f"native:{language}"]
        if not pooled or not native:
            continue
        same = [r for r in pooled if r["lineage"] and target_language(r) == language]
        size = min(len(pooled), len(native))
        first = lambda rows, count: sorted(rows, key=lambda r: r["index"])[:count]
        rows.append({
            "target": language, "sample": size,
            "pooled": {**cell(pooled, language),
                       "classes_in_sample": cell(first(pooled, size), language)["error_classes"]},
            "pooled_same_target": {
                **cell(same, language),
                "classes_in_sample": cell(first(same, size), language)["error_classes"]},
            "native": {**cell(native, language),
                       "classes_in_sample": cell(first(native, size), language)["error_classes"]}})
    return rows


def fidelity(records):
    rows = []
    groups = by_group([r for r in records if r["arm"] == "seed"],
                      lambda r: (target_language(r), r["lineage"]["target"]["source"]))
    for language in LANGUAGES:
        chosen = {source: found for (name, source), found in groups.items() if name == language}
        whole = [r for found in chosen.values() for r in found]
        named = [("all", whole)] + sorted(chosen.items(), key=lambda p: (-len(p[1]), p[0]))
        for source, found in named:
            if not found:
                continue
            kept = Counter()
            for record in found:
                target = record["targets"].get(language)
                before = (record["original"] or {}).get("status")
                after = target["runs"][0]["status"] if target and target["runs"] else "failed"
                kept["seeds"] += 1
                kept["original_ok"] += before == "ok"
                kept["lifted_ok"] += after == "ok"
                kept["both_ok"] += before == after == "ok"
                kept["broken"] += before == "ok" and after != "ok"
                kept["repaired"] += before not in ("ok", None) and after == "ok"
            rows.append({"language": language, "source": source, **{
                name: kept[name] for name in ("seeds", "original_ok", "lifted_ok", "both_ok",
                                              "broken", "repaired")},
                "kept_percent": percent(kept["both_ok"], kept["original_ok"])})
    return rows


def broken_table(records, limit=TOP_CLASSES):
    tables = {}
    for language in LANGUAGES:
        counts = Counter()
        details = defaultdict(Counter)
        examples = {}
        for record in records:
            if record["arm"] != "seed" or (record["original"] or {}).get("status") != "ok" \
                    or target_language(record) != language:
                continue
            target = record["targets"][language]
            if not target["runs"] or target["runs"][0]["status"] == "ok":
                continue
            name = target["runs"][0]["error_class"]
            counts[name] += 1
            details[name][target["runs"][0]["error_detail"]] += 1
            examples.setdefault(name, record["id"])
        tables[language] = [{"class": name, "count": count, "example": examples[name],
                             "details": details[name].most_common(3)}
                            for name, count in counts.most_common(limit)]
    return tables


def throughput(records, meta):
    clock = Counter()
    for record in records:
        clock.update(record["seconds"])
        for target in record["targets"].values():
            clock.update(target["seconds"])
    total = sum(clock.values())
    seconds = meta.get("seconds") or 0
    executions = sum(len(t["runs"]) for r in records for t in r["targets"].values())
    return {"candidates": len(records), "executions": executions, "seconds": seconds,
            "jobs": meta.get("jobs"), "worker_failures": len(meta.get("lost", ())),
            "candidates_per_second": round(len(records) / seconds, 2) if seconds else None,
            "executions_per_second": round(executions / seconds, 2) if seconds else None,
            "worker_seconds": {name: round(value, 1) for name, value in clock.most_common()},
            "split_percent": {name: percent(value, total) for name, value in clock.most_common()}}


def summarise(records, meta):
    records = sorted(records, key=lambda r: (r["arm"], r["index"]))
    arms = [arm for arm in meta["arms"] if any(r["arm"] == arm for r in records)]
    pooled = [r for r in records if r["arm"] == "pooled"]
    modes = range(len(meta["modes"]))
    mixes = ("single origin", "two origins", "three origins")
    return {
        "meta": meta,
        "arms": [{"arm": arm, "target": language, "mode": meta["modes"][mode],
                  **cell([r for r in records if r["arm"] == arm], language, mode)}
                 for arm in arms for language in LANGUAGES for mode in modes],
        "origin_mix": breakdown(pooled, mix_of, mixes),
        "program_language": breakdown(pooled, target_language, LANGUAGES),
        "ablation": ablation(records),
        "errors": {language: error_table(records, language) for language in LANGUAGES},
        "builtins": builtin_table([r for r in records if r["arm"] != "seed"]),
        "dialect": dialect_table([r for r in records if r["arm"] != "seed"]),
        "depth": depth_table(records, arms),
        "syntax_failures": syntax_table(records),
        "stage_failures": failure_table(records),
        "findings": finding_table(records),
        "dropped": dropped_table(records),
        "triage_confirmed": all("dropped" in run for r in records for t in r["targets"].values()
                                for run in t["runs"]),
        "fidelity": fidelity(records),
        "fidelity_errors": broken_table(records),
        "throughput": throughput(records, meta),
    }


def shown(value):
    if value is None:
        return "-"
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ") \
        .replace("<", "&lt;")


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(shown(v) for v in row) + " |" for row in rows]
    return lines + [""]


def cell_columns(entry):
    share = entry["status_percent"]
    return [entry["syntax_valid_percent"], *(share[name] for name in STATUSES),
            entry["median_bytes"]]


CELL_HEADER = ("syntax-valid %", "ok %", "error %", "timeout %", "crash %", "sanitizer %",
               "median bytes")


def arm_section(summary):
    lines = ["## 1. Arms by target language", "",
             "Syntax-valid is a share of lifted sources. Run statuses are shares of the "
             "syntax-valid programs.", ""]
    many = len(summary["meta"]["modes"]) > 1
    rows = [[e["arm"], e["target"] + (f" ({e['mode']})" if many else ""), e["candidates"],
             e["mutate_failures"], e["prepare_failures"], e["lift_failures"],
             e["load_failures"] + e["other_failures"], *cell_columns(e)]
            for e in summary["arms"]]
    return lines + table(("arm", "lifted to", "candidates", "mutate fail", "prepare fail",
                          "lift fail", "other fail") + CELL_HEADER, rows)


def matrix(rows, value):
    groups = list(dict.fromkeys(row["group"] for row in rows))
    found = {(row["group"], row["target"]): value(row) for row in rows}
    return table(("", *LANGUAGES), [[g, *(found[g, t] for t in LANGUAGES)] for g in groups])


def origin_section(summary):
    lines = ["## 2. Pooled arm by origin", ""]
    for title, name in (("Number of languages mixed in the candidate", "origin_mix"),
                        ("Language of the mutated program", "program_language")):
        lines += [f"### {title}", ""]
        lines += table((title.split()[0].lower() if name == "x" else "group", "lifted to",
                        "candidates", *CELL_HEADER),
                       [[e["group"], e["target"], e["candidates"], *cell_columns(e)]
                        for e in summary[name]])
    lines += ["### Run-ok % matrix: language of the mutated program (row) by lifted-to language "
              "(column)", ""]
    return lines + matrix(summary["program_language"], lambda e: e["status_percent"]["ok"])


def ablation_section(summary):
    lines = ["## Ablation: pooled against native", ""]
    if not summary["ablation"]:
        return lines + ["The run does not contain both a pooled and a native arm.", ""]
    rows = []
    for entry in summary["ablation"]:
        for name, title in (("native", f"native:{entry['target']}"), ("pooled", "pooled"),
                            ("pooled_same_target",
                             f"pooled, {entry['target']} program mutated")):
            found = entry[name]
            rows.append([entry["target"], title, found["runs"], found["syntax_valid_percent"],
                         f"{found['status_percent']['ok']} +/- {found['ok_margin']}",
                         found["status_percent"]["timeout"], found["error_classes"],
                         f"{found['classes_in_sample']} / {min(found['candidates'], entry['sample'])}"])
    lines += table(("lifted to", "arm", "runs", "syntax-valid %", "ok % (95% interval)",
                    "timeout %", "distinct error classes",
                    "distinct error classes / equal-sized sample"), rows)
    for entry in summary["ablation"]:
        native, pooled = entry["native"], entry["pooled"]
        gap = (pooled["status_percent"]["ok"] or 0) - (native["status_percent"]["ok"] or 0)
        noise = math.hypot(pooled["ok_margin"] or 0, native["ok_margin"] or 0)
        verdict = "within sampling noise" if abs(gap) <= noise else "larger than sampling noise"
        lines.append(f"- {entry['target']}: pooled runs end ok {gap:+.1f} points against native "
                     f"({verdict}, about {noise:.1f} points); distinct error classes in "
                     f"{entry['sample']} candidates: {pooled['classes_in_sample']} pooled, "
                     f"{native['classes_in_sample']} native.")
    return lines + ["", "This pilot measures validity and survival. It does not measure coverage "
                    "or bug finding, so it does not show whether either arm fuzzes better. More "
                    "error classes mean more varied ways to stop, not deeper testing.", ""]


def names(pairs):
    return ", ".join(f"`{name}` {count}" for name, count in pairs if name)


def error_section(summary):
    lines = ["## 3. Runtime error classes", "",
             "All arms together. The example is the smallest program of the class.", ""]
    for language in LANGUAGES:
        found = summary["errors"][language]
        lines += [f"### Lifted to {language}: {found['total']} non-ok runs, "
                  f"{found['distinct']} classes", ""]
        lines += table(("class", "count", "pooled", "native", "seed", "most common", "example"),
                       [[r["class"], r["count"], *(r["arms"].get(k, 0)
                                                   for k in ("pooled", "native", "seed")),
                         names(r["details"]), r["example"]] for r in found["rows"]])
    return lines


def adaptation_section(summary):
    lines = ["## 4. Adaptation", "", "### Builtins of foreign nodes (mutated arms)", ""]
    lines += table(("origin", "target", "rewritten", "unmapped", "distinct unmapped",
                    "rewritten %"),
                   [[r["origin"], r["target"], r["rewritten"], r["unmapped"],
                     r["distinct_unmapped"], r["coverage_percent"]] for r in summary["builtins"]])
    for row in summary["builtins"]:
        lines += [f"Unmapped {row['origin']} -> {row['target']}: {names(row['top'])}", ""]
    lines += ["### Foreign dialect nodes (mutated arms)", ""]
    fates = ("degraded", "pool", "null", "removed")
    return lines + table(("target", "degraded", "replaced from the pool", "NULL", "removed"),
                         [[r["target"], *(f"{r[f]['total']} ({names(r[f]['top'])})"
                                          if r[f]["total"] else "0" for f in fates)]
                          for r in summary["dialect"]])


def depth_section(summary):
    lines = ["## 5. Depth of execution of failing runs", "",
             "Each program that ended in an error was lifted a second time with a marker Print "
             "after every top-level statement and run again. Depth is the share of markers "
             "printed. The marked runs are not part of any other number. Function and class "
             "definitions count as statements.", ""]
    return lines + table(("arm", "lifted to", "error runs", "measured", "mean %", "median %",
                          "no statement completed %", "reached the last statement %"),
                         [[r["arm"], r["target"], r["error_runs"], r["measured"],
                           r["mean_percent"], r["median_percent"], r["nothing_percent"],
                           r["last_statement_percent"]] for r in summary["depth"]])


def failure_section(summary):
    found = summary["syntax_failures"]
    counts = Counter(row["target"] for row in found)
    lines = ["## 6. Syntax failures and stage exceptions", "",
             "Syntax failures: " + ", ".join(f"{n} {counts[n]}" for n in LANGUAGES), ""]
    if found:
        lines += table(("candidate", "lifted to", "error", "detail", "file"),
                       [[r["id"], r["target"], r["error_class"], r["error_detail"], r["file"]]
                        for r in found])
    lines += [f"Stage exceptions: {sum(r['count'] for r in summary['stage_failures'])}", ""]
    if summary["stage_failures"]:
        lines += table(("stage", "lifted to", "type", "message", "count", "example", "file"),
                       [[r["stage"], r["target"], r["type"], r["message"], r["count"],
                         r["example"], r["file"]] for r in summary["stage_failures"]])
    return lines


def dropped_table(records):
    return [{"id": record["id"], "target": language, "mode": run["mode"], **run["dropped"]}
            for record in records for language, target in record["targets"].items()
            for run in target["runs"] if run.get("dropped")]


def dropped_line(summary):
    if not summary["triage_confirmed"]:
        return "This run was recorded before crashes were checked for stack exhaustion."
    dropped = summary["dropped"]
    listed = ", ".join(f"{row['id']} ({row['target']})" for row in dropped)
    return f"Dropped as stack exhaustion, and not counted above: {len(dropped)}" \
        + (f": {listed}." if dropped else ".")


def parents_shown(finding):
    if finding["crashing_parents"] is None:
        return "-"
    return ", ".join(finding["crashing_parents"]) or "none"


def finding_section(summary):
    found = summary["findings"]
    fresh = [r for r in found if r["mutated"] and r["reproduces"] and not r["crashing_parents"]]
    lines = ["## 7. Interpreter crashes", "",
             f"{len(found)} crashing runs, {len({r['signature'] for r in found})} signatures. "
             f"{sum(1 for r in found if r['reproduces'])} reproduce when run again. "
             f"{len(fresh)} reproduce and have no parent that crashes the same interpreter "
             "without mutation. The seeds include upstream regression tests, so a crash can be a "
             "known bug, or intended by the test.", "",
             dropped_line(summary), ""]
    if not summary["findings"]:
        return lines + ["None.", ""]
    return lines + table(("candidate", "language", "mode", "signature", "summary",
                          "reproduced", "survives a 1 GB stack", "seed", "original seed file",
                          "unmutated parents that crash", "directory"),
                         [[r["id"], r["target"], r["mode"], r["signature"], r["summary"],
                           r.get("reproduced") or ("yes" if r["reproduces"] else "no"),
                           {True: "yes", False: "no"}.get(r.get("survived_big_stack"), "-"),
                           f"{r['seed']['id']} ({r['seed']['source']})",
                           r["original"] or "-", parents_shown(r), r["directory"]]
                          for r in summary["findings"]])


def throughput_section(summary):
    found = summary["throughput"]
    lines = ["## 8. Throughput", "",
             f"{found['candidates']} candidates and {found['executions']} executions in "
             f"{found['seconds']} s with {found['jobs']} jobs: {found['candidates_per_second']} "
             f"candidates/s, {found['executions_per_second']} executions/s. Tasks lost to a dead "
             f"or overdue worker: {found['worker_failures']}.", ""]
    return lines + table(("stage", "worker seconds", "share %"),
                         [[name, seconds, found["split_percent"][name]]
                          for name, seconds in found["worker_seconds"].items()])


def fidelity_section(summary):
    lines = ["## 9. Seed fidelity: original file against its lift to the same language", "",
             "Kept is the share of seeds whose original file runs ok that still run ok after "
             "translation and lifting.", ""]
    lines += table(("language", "source", "seeds", "original ok", "lifted ok", "both ok",
                    "broken", "ok only after lifting", "kept %"),
                   [[r["language"], r["source"], r["seeds"], r["original_ok"], r["lifted_ok"],
                     r["both_ok"], r["broken"], r["repaired"], r["kept_percent"]]
                    for r in summary["fidelity"]])
    for language in LANGUAGES:
        rows = summary["fidelity_errors"][language]
        if rows:
            lines += [f"### Why {language} seeds broke", ""]
            lines += table(("class", "count", "most common", "example"),
                           [[r["class"], r["count"], names(r["details"]), r["example"]]
                            for r in rows])
    return lines


def render(summary):
    meta = summary["meta"]
    lines = ["# Pilot: three languages mutating together", "",
             f"Run `{meta['run']}`, seed {meta['seed']}, timeout {meta['timeout']} s, modes "
             f"{', '.join(meta['modes'])}. Generated by `python3 -m testing.pilot`.", ""]
    lines += ["Weights of seed sources as mutation target and in the seed arm (1 when not listed; "
              "donors are not weighted): "
              + (", ".join(f"`{k}` {v}" for k, v in meta["weights"].items()) or "none") + ".", ""]
    for part in (arm_section, origin_section, ablation_section, error_section,
                 adaptation_section, depth_section, failure_section, finding_section,
                 throughput_section, fidelity_section):
        lines += part(summary)
    return "\n".join(lines).rstrip() + "\n"


def parse_arguments(argv):
    parser = argparse.ArgumentParser(prog="python3 -m testing.pilot")
    parser.add_argument("--mutants", type=int, default=1000)
    parser.add_argument("--native-mutants", type=int)
    parser.add_argument("--seeds-baseline", type=int, default=300)
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--modes", default="default")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--corpus", type=Path, default=pipeline.IR_ROOT)
    parser.add_argument("--pool-size", type=int, default=400)
    parser.add_argument("--no-depth", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--render", type=Path, metavar="RUN_DIRECTORY")
    parser.add_argument("--show", metavar="CANDIDATE_ID")
    parser.add_argument("--language", choices=LANGUAGES)
    options = parser.parse_args(argv)
    options.arms = [arm for arm in options.arms.split(",") if arm]
    options.modes = [mode for mode in options.modes.split(",") if mode]
    for arm in options.arms:
        try:
            parse_arm(arm)
        except ValueError as problem:
            parser.error(str(problem))
    if not options.arms or not options.modes:
        parser.error("--arms and --modes must not be empty")
    if options.jobs < 1 or options.timeout <= 0 or options.pool_size < 1:
        parser.error("--jobs, --timeout and --pool-size must be positive")
    if options.native_mutants is None:
        options.native_mutants = max(1, round(options.mutants * 0.3))
    if options.out is None:
        options.out = OUT_ROOT / time.strftime(f"%Y%m%d-%H%M%S-s{options.seed}")
    return options


def anchored(directory):
    directory.mkdir(parents=True, exist_ok=True)
    handle = Path(f"/proc/self/fd/{os.open(directory, os.O_RDONLY | os.O_DIRECTORY)}")
    return handle if handle.exists() else directory


def plan(options, languages):
    sizes = {"pooled": options.mutants, "native": options.native_mutants,
             "seed": options.seeds_baseline * languages}
    rows = [[(arm, index) for index in range(sizes[arm.partition(":")[0]])]
            for arm in options.arms]
    return [task for row in rows for task in row]


def build_settings(options, base=None):
    base = base or options.out.parent
    corpus = Corpus(options.corpus)
    return Settings(corpus, corpus.pool(options.pool_size), options.seed, tuple(options.modes),
                    options.timeout, depth=not options.no_depth,
                    bugs=BugStore(base / "bugs", options.out.name),
                    crashes=str(base / options.out.name / "crashes"))


def read_records(directory):
    with open(directory / RECORDS, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def publish(directory, records, meta, report=None):
    summary = summarise(records, meta)
    text = render(summary)
    (directory / SUMMARY).write_text(json.dumps(summary, indent=1), encoding="utf-8")
    (directory / "pilot.md").write_text(text, encoding="utf-8")
    if report is not None:
        report.write_text(text, encoding="utf-8")
    return summary, text


def run_pilot(options, base):
    directory = base / options.out.name
    directory.mkdir(exist_ok=True)
    settings = build_settings(options, base)
    tasks = plan(options, len(settings.corpus.languages()))
    meta = {"run": options.out.name, "seed": options.seed, "timeout": options.timeout,
            "modes": options.modes, "arms": options.arms, "jobs": options.jobs,
            "corpus": settings.corpus.sizes(), "weights": settings.corpus.weights, "lost": []}
    deadline = 1800 + 30 * options.timeout * len(options.modes)
    evaluate = lambda arm, index: pipeline.evaluate(settings, arm, index)
    records = []
    started = time.monotonic()
    with open(directory / RECORDS, "w", encoding="utf-8") as handle:
        for task, good, value in pipeline.run_parallel(evaluate, tasks, options.jobs, deadline):
            if not good:
                meta["lost"].append({"task": list(task), "problem": value[-2000:]})
                print(f"lost {task}: {value[-300:]}", file=sys.stderr, flush=True)
                continue
            line = json.dumps(value, sort_keys=True).replace(str(base), str(options.out.parent))
            records.append(json.loads(line))
            handle.write(line + "\n")
            if len(records) % 200 == 0:
                rate = len(records) / (time.monotonic() - started)
                print(f"{len(records)}/{len(tasks)} ({rate:.1f}/s)", file=sys.stderr, flush=True)
    meta["seconds"] = round(time.monotonic() - started, 1)
    (directory / META).write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return records, meta


def show(options):
    arm, _, index = options.show.rpartition("-")
    settings = build_settings(options)
    key, candidate = pipeline.candidate_for(settings, arm, int(index))
    language = options.language or candidate.program.origin
    print(json.dumps(candidate.lineage), file=sys.stderr)
    sys.stdout.write(pipeline.realise_seeded(settings, candidate, key, language).source)


def main(argv=None):
    options = parse_arguments(argv)
    if options.show:
        show(options)
        return 0
    if options.render:
        meta = json.loads((options.render / META).read_text(encoding="utf-8"))
        directory, records = options.render, read_records(options.render)
    else:
        base = anchored(options.out.parent)
        directory = base / options.out.name
        records, meta = run_pilot(options, base)
    _, text = publish(directory, records, meta, options.report)
    print(text)
    print(f"written to {options.render or options.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
