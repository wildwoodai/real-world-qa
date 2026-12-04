#!/usr/bin/env node
/**
 * qa-gate.mjs — Deterministic Real-World QA Proof-of-Work Release Gate.
 *
 * Zero external dependencies (Node ESM built-ins only).
 * Enforces Ship-Artifact Parity, Continuous 24-60 fps Video Temporal Audit,
 * Real Human HID Gesture Coverage, 40 Hz OS Window/Modal Sentinel Zero-Defects,
 * and Visual Contact-Sheet Inspection Notes before allowing exit 0.
 *
 * Subcommands:
 *   init           Create a new QA run ledger JSON
 *   set-artifact   Record verified ship-artifact provenance & signature checks
 *   record-run     Attach a real-world video recording + audit.json + telemetry.json
 *   record-waiver  Waive a specific anomaly ONLY with documented visual proof
 *   status         Print current ledger summary
 *   gate           Evaluate hard release gate (0 = PASS, 2 = FAIL) + Markdown report
 *   --self-test    Run built-in gate verification suite
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

function parseArgs(argv) {
  const positional = [];
  const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const tok = argv[i];
    if (tok.startsWith("--")) {
      const key = tok.slice(2);
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith("--")) {
        flags[key] = next;
        i++;
      } else {
        flags[key] = true;
      }
    } else {
      positional.push(tok);
    }
  }
  return { positional, flags };
}

function parseBool(v, defaultVal = false) {
  if (v === undefined || v === null) return defaultVal;
  if (typeof v === "boolean") return v;
  const s = String(v).trim().toLowerCase();
  if (["true", "1", "yes", "y"].includes(s)) return true;
  if (["false", "0", "no", "n"].includes(s)) return false;
  return defaultVal;
}

function loadLedger(filePath) {
  if (!filePath || !fs.existsSync(filePath)) {
    throw new Error(`Ledger file not found: ${filePath}`);
  }
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}

function saveLedger(filePath, data) {
  fs.mkdirSync(path.dirname(path.resolve(filePath)), { recursive: true });
  fs.writeFileSync(filePath, JSON.stringify(data, null, 2) + "\n", "utf8");
}

function cmdInit(flags) {
  const file = flags.file;
  if (!file || !flags.app || !flags.target || !flags.platform) {
    throw new Error("init requires --file, --app, --target, and --platform");
  }
  const platform = String(flags.platform).toLowerCase();
  if (!["macos", "windows", "web", "mobile"].includes(platform)) {
    throw new Error("--platform must be one of macos|windows|web|mobile");
  }
  const ledger = {
    schema_version: 1,
    created_at: new Date().toISOString(),
    app: String(flags.app),
    target: String(flags.target),
    platform,
    artifact: {
      signed_verified: false,
      no_bypass_flags: false,
      signature_summary: "",
      sha256: null,
      verified_at: null,
    },
    runs: [],
    waivers: [],
  };
  saveLedger(file, ledger);
  console.log(`[qa-gate] Initialized ledger: ${file}`);
}

function cmdSetArtifact(flags) {
  const ledger = loadLedger(flags.file);
  ledger.artifact = {
    signed_verified: parseBool(flags["signed-verified"], false),
    no_bypass_flags: parseBool(flags["no-bypass-flags"], true),
    signature_summary: String(flags["signature-summary"] || flags["signature-info"] || ""),
    sha256: flags.sha256 ? String(flags.sha256) : null,
    verified_at: new Date().toISOString(),
  };
  saveLedger(flags.file, ledger);
  console.log(
    `[qa-gate] Artifact updated: signed_verified=${ledger.artifact.signed_verified}, ` +
      `no_bypass_flags=${ledger.artifact.no_bypass_flags}`
  );
}

function cmdRecordRun(flags) {
  const ledger = loadLedger(flags.file);
  if (!flags.id || !flags.journey || !flags["audit-json"]) {
    throw new Error("record-run requires --file, --id, --journey, and --audit-json");
  }
  const auditPath = path.resolve(String(flags["audit-json"]));
  if (!fs.existsSync(auditPath)) {
    throw new Error(`audit.json not found: ${auditPath}`);
  }
  const audit = JSON.parse(fs.readFileSync(auditPath, "utf8"));

  let telemetry = null;
  let telemetryPath = null;
  if (flags["telemetry-json"]) {
    telemetryPath = path.resolve(String(flags["telemetry-json"]));
    if (!fs.existsSync(telemetryPath)) {
      throw new Error(`telemetry.json not found: ${telemetryPath}`);
    }
    const rawT = JSON.parse(fs.readFileSync(telemetryPath, "utf8"));
    telemetry = {
      total_ticks: Number(rawT.total_ticks || 0),
      zero_window_ticks: Number(rawT.zero_window_ticks || 0),
      unexpected_modal_ticks: Number(rawT.unexpected_modal_ticks || 0),
      unexpected_modals_summary: rawT.unexpected_modals_summary || [],
      display_modeset_count: Number(rawT.display_modeset_count || 0),
      display_modeset_events: rawT.display_modeset_events || [],
      drag_miss_count: Number(rawT.drag_miss_count || 0),
      drag_verifications: rawT.drag_verifications || [],
      max_frame_delta: rawT.max_frame_delta || { dx: 0, dy: 0, dw: 0, dh: 0 },
      observed_pids: rawT.observed_pids || [],
    };
  }

  const videoPath = flags.video ? path.resolve(String(flags.video)) : audit.video || null;
  const hidGestures = String(flags["hid-gestures"] || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  const run = {
    id: String(flags.id),
    recorded_at: new Date().toISOString(),
    journey: String(flags.journey),
    video: videoPath,
    video_exists: videoPath ? fs.existsSync(videoPath) : false,
    audit_json: auditPath,
    telemetry_json: telemetryPath,
    no_bypass: parseBool(flags["no-bypass"], true),
    hid_gestures: hidGestures,
    visual_notes: String(flags["visual-notes"] || "").trim(),
    max_frame_jump_limit: flags["max-frame-jump"] ? Number(flags["max-frame-jump"]) : null,
    audit_summary: {
      verdict: audit.verdict,
      analysis_fps: Number(audit.analysis_fps || 0),
      total_frames: Number(audit.total_frames || 0),
      duration_sec: Number(audit.duration_sec || 0),
      anomaly_count: Number(audit.anomaly_count || 0),
      counts_by_type: audit.counts_by_type || {},
      anomaly_ids: (audit.anomalies || []).map((a) => ({
        id: a.id,
        type: a.type,
        peak_sec: a.peak_sec,
        summary: a.summary,
      })),
      anomalies_contact_sheet: audit.anomalies_contact_sheet || null,
      keyframes_contact_sheet: audit.keyframes_contact_sheet || null,
    },
    telemetry,
  };

  // Replace existing run with same ID if re-run after fixing a bug
  const existingIdx = ledger.runs.findIndex((r) => r.id === run.id);
  if (existingIdx >= 0) {
    ledger.runs[existingIdx] = run;
  } else {
    ledger.runs.push(run);
  }
  saveLedger(flags.file, ledger);
  console.log(
    `[qa-gate] Recorded ${run.id}: audit=${run.audit_summary.verdict} ` +
      `(anomalies=${run.audit_summary.anomaly_count}, fps=${run.audit_summary.analysis_fps}, ` +
      `dur=${run.audit_summary.duration_sec}s)`
  );
}

function cmdRecordWaiver(flags) {
  const ledger = loadLedger(flags.file);
  if (!flags["run-id"] || !flags["anomaly-id"] || !flags.reason) {
    throw new Error("record-waiver requires --file, --run-id, --anomaly-id, and --reason");
  }
  const reason = String(flags.reason).trim();
  if (reason.length < 20) {
    throw new Error("Waiver --reason must be >= 20 characters explaining visual proof from the 3-up contact sheet.");
  }
  ledger.waivers = ledger.waivers.filter(
    (w) => !(w.run_id === String(flags["run-id"]) && w.anomaly_id === String(flags["anomaly-id"]))
  );
  ledger.waivers.push({
    run_id: String(flags["run-id"]),
    anomaly_id: String(flags["anomaly-id"]),
    reason,
    waived_at: new Date().toISOString(),
  });
  saveLedger(flags.file, ledger);
  console.log(`[qa-gate] Recorded waiver for ${flags["run-id"]}/${flags["anomaly-id"]}`);
}

function evaluateGate(ledger) {
  const blockers = [];
  const waiverSet = new Set(ledger.waivers.map((w) => `${w.run_id}::${w.anomaly_id}`));

  // 1. Ship-Artifact Parity
  if (!ledger.artifact?.signed_verified) {
    blockers.push("Ship-artifact verification missing (`signed_verified` is false; run `set-artifact`).");
  }
  if (!ledger.artifact?.no_bypass_flags) {
    blockers.push("Ship-artifact parity failed (`no_bypass_flags` is false; must test without auth/license/launcher bypasses).");
  }

  // 2. Minimum recorded journeys
  if (!ledger.runs || ledger.runs.length === 0) {
    blockers.push("No continuous real-world video QA runs recorded.");
  }

  let totalHidGestures = new Set();
  let hasUnbypassedRun = false;
  let totalUnresolvedAnomalies = 0;

  for (const r of ledger.runs || []) {
    if (r.no_bypass) hasUnbypassedRun = true;
    for (const g of r.hid_gestures || []) totalHidGestures.add(g);

    if (!r.video || !r.video_exists) {
      blockers.push(`${r.id}: Recorded video file missing (${r.video || "unset"}).`);
    }
    const fps = r.audit_summary?.analysis_fps || 0;
    const dur = r.audit_summary?.duration_sec || 0;
    if (fps < 24) {
      blockers.push(`${r.id}: Analysis frame rate too low (${fps} fps < 24 fps minimum).`);
    }
    if (dur < 2.0) {
      blockers.push(`${r.id}: Recording too short (${dur}s < 2.0s minimum).`);
    }

    const unresolved = (r.audit_summary?.anomaly_ids || []).filter(
      (a) => !waiverSet.has(`${r.id}::${a.id}`)
    );
    totalUnresolvedAnomalies += unresolved.length;
    if (unresolved.length > 0) {
      const sample = unresolved
        .slice(0, 3)
        .map((a) => `${a.id}:${a.type}@${a.peak_sec}s`)
        .join(", ");
      blockers.push(`${r.id}: ${unresolved.length} unresolved temporal anomaly(s) (${sample}).`);
    }

    if (!r.visual_notes || r.visual_notes.length < 15) {
      blockers.push(`${r.id}: Visual inspection notes missing or too brief (< 15 chars).`);
    }

    if (r.telemetry) {
      if (r.telemetry.zero_window_ticks > 0) {
        blockers.push(
          `${r.id}: Window disappeared during session (zero_window_ticks=${r.telemetry.zero_window_ticks}).`
        );
      }
      if (r.telemetry.unexpected_modal_ticks > 0) {
        blockers.push(
          `${r.id}: Unexpected OS modal/SecurityAgent detected (unexpected_modal_ticks=${r.telemetry.unexpected_modal_ticks}, ` +
            `${(r.telemetry.unexpected_modals_summary || []).join("; ")}).`
        );
      }
      if ((r.telemetry.display_modeset_count || 0) > 0 && !waiverSet.has(`${r.id}::DISPLAY_MODESET`)) {
        const evs = (r.telemetry.display_modeset_events || [])
          .slice(0, 3)
          .map((e) => `${e.from_hz}->${e.to_hz}Hz@${e.t}s`)
          .join(", ");
        blockers.push(
          `${r.id}: Unrequested hardware display modeset detected (display_modeset_count=${r.telemetry.display_modeset_count}` +
            `${evs ? `: ${evs}` : ""}) — causes physical display blackout/cutout below screen capture!`
        );
      }
      if ((r.telemetry.drag_miss_count || 0) > 0 && !waiverSet.has(`${r.id}::DRAG_MISS`)) {
        const missed = (r.telemetry.drag_verifications || [])
          .filter((d) => !d.hit_verified)
          .map((d) => `#${d.index}:${d.label}(mad=${d.max_mad})`)
          .join(", ");
        blockers.push(
          `${r.id}: ${r.telemetry.drag_miss_count} drag gesture(s) produced zero visual movement (${missed || "target missed"}) — coordinates missed the slider/control!`
        );
      }
      if (r.max_frame_jump_limit !== null && r.max_frame_jump_limit !== undefined) {
        const d = r.telemetry.max_frame_delta || { dx: 0, dy: 0, dw: 0, dh: 0 };
        const worst = Math.max(d.dx || 0, d.dy || 0, d.dw || 0, d.dh || 0);
        if (worst > r.max_frame_jump_limit) {
          blockers.push(
            `${r.id}: Window geometry jump (${worst.toFixed(1)}pt) exceeded limit (${r.max_frame_jump_limit}pt).`
          );
        }
      }
    }
  }

  if ((ledger.runs || []).length > 0 && !hasUnbypassedRun) {
    blockers.push("At least one QA run must execute with `no_bypass=true` on the real user entrypoint.");
  }
  if ((ledger.runs || []).length > 0 && totalHidGestures.size < 2) {
    blockers.push(
      `Insufficient real human HID gesture coverage (${totalHidGestures.size} distinct gestures; minimum 2, e.g. hover + drag/click).`
    );
  }

  return {
    passed: blockers.length === 0,
    blockers,
    total_unresolved_anomalies: totalUnresolvedAnomalies,
    distinct_hid_gestures: Array.from(totalHidGestures),
  };
}

function renderMarkdown(ledger, result) {
  const lines = [
    `# Real-World QA Proof-of-Work Report — \`${result.passed ? "PASS" : "FAIL"}\``,
    "",
    `- **App:** ${ledger.app}`,
    `- **Target Artifact:** \`${ledger.target}\` (\`${ledger.platform}\`)`,
    `- **Ship-Artifact Parity:** signed_verified=\`${ledger.artifact.signed_verified}\`, no_bypass_flags=\`${ledger.artifact.no_bypass_flags}\``,
    `- **Signature / Provenance:** ${ledger.artifact.signature_summary || "N/A"}`,
    `- **Distinct Real HID Gestures:** ${result.distinct_hid_gestures.join(", ") || "None"}`,
    "",
    "## Recorded Continuous Video Runs",
    "",
    "| Run | Journey | Capture | Temporal Audit | OS Sentinel | Visual Proof |",
    "| :--- | :--- | :--- | :--- | :--- | :--- |",
  ];
  for (const r of ledger.runs || []) {
    const cap = `${r.audit_summary.duration_sec}s @ ${r.audit_summary.analysis_fps} fps (${r.audit_summary.total_frames}f)`;
    const aud = `${r.audit_summary.verdict} (${r.audit_summary.anomaly_count} anomalies)`;
    const sent = r.telemetry
      ? `zero_win=${r.telemetry.zero_window_ticks}, modals=${r.telemetry.unexpected_modal_ticks}, modesets=${r.telemetry.display_modeset_count || 0}, drag_miss=${r.telemetry.drag_miss_count || 0}`
      : "N/A";
    lines.push(`| \`${r.id}\` | ${r.journey} | ${cap} | ${aud} | ${sent} | ${r.visual_notes} |`);
  }
  if (ledger.waivers && ledger.waivers.length > 0) {
    lines.push("", "## Waivers (Visually Verified Benign)", "");
    for (const w of ledger.waivers) {
      lines.push(`- \`${w.run_id}/${w.anomaly_id}\`: ${w.reason}`);
    }
  }
  if (!result.passed) {
    lines.push("", "## Gate Blockers (MUST FIX)", "");
    for (const b of result.blockers) {
      lines.push(`- ${b}`);
    }
  }
  return lines.join("\n") + "\n";
}

function cmdStatus(flags) {
  const ledger = loadLedger(flags.file);
  const res = evaluateGate(ledger);
  console.log(renderMarkdown(ledger, res));
}

function cmdGate(flags) {
  const ledger = loadLedger(flags.file);
  const res = evaluateGate(ledger);
  const md = renderMarkdown(ledger, res);
  if (flags.markdown) {
    fs.mkdirSync(path.dirname(path.resolve(String(flags.markdown))), { recursive: true });
    fs.writeFileSync(String(flags.markdown), md, "utf8");
  }
  if (res.passed) {
    console.log(`[qa-gate] PASS — All real-world QA gates satisfied (${ledger.runs.length} run(s)).`);
    if (flags.markdown) console.log(`[qa-gate] Report written to ${flags.markdown}`);
    process.exit(0);
  } else {
    console.error(`[qa-gate] FAIL — ${res.blockers.length} blocker(s):`);
    for (const b of res.blockers) console.error(`  - ${b}`);
    process.exit(2);
  }
}

function runSelfTest() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "rwqa_gate_test_"));
  try {
    const ledgerFile = path.join(tmp, "ledger.json");
    const fakeVid = path.join(tmp, "session.mov");
    fs.writeFileSync(fakeVid, "fake-video-bytes");

    const badAudit = path.join(tmp, "bad_audit.json");
    fs.writeFileSync(
      badAudit,
      JSON.stringify({
        video: fakeVid,
        verdict: "FAIL",
        analysis_fps: 60,
        total_frames: 600,
        duration_sec: 10.0,
        anomaly_count: 1,
        counts_by_type: { BLACK_FLASH: 1 },
        anomalies: [{ id: "ANOM-001", type: "BLACK_FLASH", peak_sec: 3.2, summary: "2f black flash" }],
      })
    );

    const goodAudit = path.join(tmp, "good_audit.json");
    fs.writeFileSync(
      goodAudit,
      JSON.stringify({
        video: fakeVid,
        verdict: "PASS",
        analysis_fps: 60,
        total_frames: 600,
        duration_sec: 10.0,
        anomaly_count: 0,
        counts_by_type: { BLACK_FLASH: 0 },
        anomalies: [],
      })
    );

    const badTelem = path.join(tmp, "bad_telem.json");
    fs.writeFileSync(
      badTelem,
      JSON.stringify({
        total_ticks: 400,
        zero_window_ticks: 2,
        unexpected_modal_ticks: 1,
        unexpected_modals_summary: ["SecurityAgent:Keychain@L1000"],
        display_modeset_count: 1,
        display_modeset_events: [{ t: 2.1, from_hz: 120, to_hz: 59.94 }],
        drag_miss_count: 1,
        drag_verifications: [{ index: 3, label: "drag_slider", max_mad: 0.02, hit_verified: false }],
        max_frame_delta: { dx: 0, dy: 0, dw: 0, dh: 0 },
      })
    );

    const goodTelem = path.join(tmp, "good_telem.json");
    fs.writeFileSync(
      goodTelem,
      JSON.stringify({
        total_ticks: 400,
        zero_window_ticks: 0,
        unexpected_modal_ticks: 0,
        unexpected_modals_summary: [],
        max_frame_delta: { dx: 0, dy: 0, dw: 0, dh: 0 },
      })
    );

    cmdInit({ file: ledgerFile, app: "DemoApp 1.0", target: "/Applications/DemoApp.app", platform: "macos" });

    // Case 1: Should fail with missing artifact + glitch + bad telemetry
    cmdRecordRun({
      file: ledgerFile,
      id: "RUN-1",
      journey: "Bad playback",
      video: fakeVid,
      "audit-json": badAudit,
      "telemetry-json": badTelem,
      "hid-gestures": "hover_toolbar",
      "visual-notes": "Saw black flash in 3-up sheet",
    });
    const res1 = evaluateGate(loadLedger(ledgerFile));
    if (res1.passed || res1.blockers.length < 6) {
      throw new Error(`Expected FAIL with >=6 blockers (incl. modeset + drag_miss), got passed=${res1.passed} blockers=${res1.blockers.length}`);
    }
    console.log(`  [PASS] Bad run cleanly blocked (${res1.blockers.length} blockers caught).`);

    // Case 2: Verify ship artifact & replace RUN-1 with clean audited run -> MUST PASS
    cmdSetArtifact({
      file: ledgerFile,
      "signed-verified": "true",
      "no-bypass-flags": "true",
      "signature-summary": "Developer ID Notarized, unified DR",
    });
    cmdRecordRun({
      file: ledgerFile,
      id: "RUN-1",
      journey: "Clean playback + hover + drag",
      video: fakeVid,
      "audit-json": goodAudit,
      "telemetry-json": goodTelem,
      "hid-gestures": "hover_toolbar,drag_playhead_playing",
      "visual-notes": "Inspected 3x2 keyframes contact sheet: crisp HDR, 0 flicker, 0 clipping",
    });
    const ledger2 = loadLedger(ledgerFile);
    const res2 = evaluateGate(ledger2);
    if (!res2.passed) {
      throw new Error(`Expected PASS on clean run, got blockers: ${res2.blockers.join("; ")}`);
    }
    const md = renderMarkdown(ledger2, res2);
    if (!md.includes("PASS") || !md.includes("hover_toolbar")) {
      throw new Error("Markdown report missing expected fields");
    }
    console.log("  [PASS] Clean verified ship-artifact run passed gate cleanly.");
    console.log("[self-test] qa-gate.mjs PASSED.");
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

try {
  const { positional, flags } = parseArgs(process.argv.slice(2));
  if (flags["self-test"]) {
    runSelfTest();
    process.exit(0);
  }
  const sub = positional[0];
  switch (sub) {
    case "init":
      cmdInit(flags);
      break;
    case "set-artifact":
      cmdSetArtifact(flags);
      break;
    case "record-run":
      cmdRecordRun(flags);
      break;
    case "record-waiver":
      cmdRecordWaiver(flags);
      break;
    case "status":
      cmdStatus(flags);
      break;
    case "gate":
      cmdGate(flags);
      break;
    default:
      console.error(
        "Usage: qa-gate.mjs <init|set-artifact|record-run|record-waiver|status|gate|--self-test> [options]"
      );
      process.exit(1);
  }
} catch (err) {
  console.error(`ERROR: ${err.message}`);
  process.exit(1);
}
