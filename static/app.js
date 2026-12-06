const nicheSelect = document.getElementById("nicheSelect");
const businessNameEl = document.getElementById("businessName");
const businessContextEl = document.getElementById("businessContext");
const callBtn = document.getElementById("callBtn");
const refreshBtn = document.getElementById("refreshBtn");
const statusBadge = document.getElementById("statusBadge");
const dbBadge = document.getElementById("dbBadge");
const gcalBtn = document.getElementById("gcalBtn");
const voiceOrb = document.getElementById("voiceOrb");
const callTimerEl = document.getElementById("callTimer");
const heroTitle = document.getElementById("heroTitle");
const transcriptEl = document.getElementById("transcript");
const toolTraceEl = document.getElementById("toolTrace");
const meetingsBody = document.getElementById("meetingsBody");
const remoteAudio = document.getElementById("remoteAudio");
const metricAgent = document.getElementById("metricAgent");
const metricLatency = document.getElementById("metricLatency");
const metricDelegations = document.getElementById("metricDelegations");
const summaryCard = document.getElementById("summaryCard");
const summaryJson = document.getElementById("summaryJson");
const webhookBadge = document.getElementById("webhookBadge");

const NICHES = {
  agency: {
    name: "Apex AI Solutions",
    context: "AI & Software Consulting Agency. Services: Discovery calls, technical audits, and custom AI agent builds. Hours: Mon-Fri 9:00 AM - 5:00 PM.",
  },
  clinic: {
    name: "BrightSmile Dental Clinic",
    context: "Family & Cosmetic Dentistry. Services: Routine cleanings, emergency toothache visits, whitening, and Invisalign consultations. Hours: Mon-Fri 9:00 AM - 5:00 PM.",
  },
  law: {
    name: "Sterling & Associates Law",
    context: "Corporate, Immigration & Family Law Firm. Services: 30-min initial legal consultations. Maintain strict confidentiality and professional tone. Hours: Mon-Fri 9:00 AM - 5:00 PM.",
  },
  realestate: {
    name: "Skyline Realty Group",
    context: "Residential & Commercial Real Estate. Services: Property viewings, buyer/seller consultations, and market valuations. Hours: Mon-Sat 9:00 AM - 6:00 PM.",
  },
  custom: { name: "", context: "" },
};

nicheSelect.addEventListener("change", () => {
  const preset = NICHES[nicheSelect.value];
  if (preset) {
    businessNameEl.value = preset.name;
    businessContextEl.value = preset.context;
  }
});

let pc = null;
let dc = null;
let localStream = null;
let isCallActive = false;
let lastSpeaker = null;
let lastBubbleBody = null;
let transcriptHistory = [];
let delegationCount = 0;
let hangupTimer = null;
let timerInterval = null;
let callSeconds = 0;
let audioCtx = null;
let animFrameId = null;

const FAREWELL_RE = /\b(bye|goodbye|good bye|take care|have a great day|have a good day|talk soon|hang up)\b/i;

function formatTimer(sec) {
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function startTimer() {
  callSeconds = 0;
  callTimerEl.textContent = "00:00";
  timerInterval = setInterval(() => {
    callSeconds += 1;
    callTimerEl.textContent = formatTimer(callSeconds);
  }, 1000);
}

function stopTimer() {
  if (timerInterval) clearInterval(timerInterval);
  timerInterval = null;
}

function startAudioVisualizer(stream) {
  try {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const src = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    src.connect(analyser);
    const data = new Uint8Array(analyser.frequencyBinCount);

    const tick = () => {
      if (!isCallActive) return;
      analyser.getByteFrequencyData(data);
      const avg = data.reduce((a, b) => a + b, 0) / data.length;
      const scale = 1 + Math.min(avg / 180, 0.22);
      voiceOrb.style.transform = `scale(${scale.toFixed(3)})`;
      animFrameId = requestAnimationFrame(tick);
    };
    animFrameId = requestAnimationFrame(tick);
  } catch {
    // Fallback to CSS animations if AudioContext is restricted
  }
}

function stopAudioVisualizer() {
  if (animFrameId) cancelAnimationFrame(animFrameId);
  animFrameId = null;
  if (audioCtx) audioCtx.close().catch(() => {});
  audioCtx = null;
  voiceOrb.style.transform = "scale(1)";
}

function checkAutoHangup() {
  if (!isCallActive || hangupTimer || transcriptHistory.length < 2) return;
  const last = transcriptHistory[transcriptHistory.length - 1];
  const prev = transcriptHistory[transcriptHistory.length - 2];
  if (last.role === "aria" && prev.role === "caller" && FAREWELL_RE.test(prev.text) && FAREWELL_RE.test(last.text)) {
    appendFeed(toolTraceEl, "delegate", "AUTO HANGUP", "Farewell detected — wrapping up call...");
    hangupTimer = setTimeout(() => {
      hangupTimer = null;
      if (isCallActive) stopCall(true);
    }, 2500);
  }
}

function setStatus(text, cls) {
  statusBadge.innerHTML = `<span class="dot"></span>${text}`;
  statusBadge.className = `pill ${cls}`;
  voiceOrb.className = `voice-orb ${cls}`;
  if (cls === "live") heroTitle.textContent = "Live voice call in progress";
  else if (cls === "connecting") heroTitle.textContent = "Connecting secure voice channel...";
  else heroTitle.textContent = "Ready to take your call";
}

function setStage(stage) {
  document.querySelectorAll(".stage-pill").forEach((el) => {
    el.className = "stage-pill" + (el.dataset.stage === "handoff" ? " handoff" : "");
    if (el.dataset.stage === stage) {
      if (stage === "confirmed") el.classList.add("confirmed-active");
      else if (stage === "handoff") el.classList.add("handoff-active");
      else el.classList.add("active");
    }
  });
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function appendDelta(cssClass, label, delta) {
  const empty = transcriptEl.querySelector(".empty");
  if (empty) empty.remove();

  const role = cssClass === "user" ? "caller" : "aria";
  if (lastSpeaker !== cssClass || !lastBubbleBody) {
    const div = document.createElement("div");
    div.className = `msg ${cssClass}`;
    const body = document.createElement("div");
    div.innerHTML = `<div class="label">${label}</div>`;
    div.appendChild(body);
    transcriptEl.appendChild(div);
    lastSpeaker = cssClass;
    lastBubbleBody = body;
    transcriptHistory.push({ role, text: delta });
  } else {
    transcriptHistory[transcriptHistory.length - 1].text += delta;
  }
  lastBubbleBody.textContent += delta;
  transcriptEl.scrollTop = transcriptEl.scrollHeight;
  checkAutoHangup();
}

function appendFeed(container, cssClass, label, text) {
  const empty = container.querySelector(".empty");
  if (empty) empty.remove();

  const div = document.createElement("div");
  div.className = `msg ${cssClass}`;
  div.innerHTML = `<div class="label">${label}</div><div>${escapeHtml(text)}</div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

async function loadSystemStatus() {
  try {
    const res = await fetch("/health");
    const health = await res.json();
    const cal = health.calendar || {};

    dbBadge.textContent = health.database === "neon_postgres" ? "CRM: Cloud Synced" : "CRM: Local Mode";
    dbBadge.className = health.database === "neon_postgres" ? "pill synced" : "pill warn";

    if (cal.connected) {
      gcalBtn.textContent = "Calendar: Synced";
      gcalBtn.className = "pill synced";
      gcalBtn.removeAttribute("href");
    } else if (cal.has_credentials) {
      gcalBtn.textContent = "Connect Calendar";
      gcalBtn.className = "pill warn";
      gcalBtn.href = "/auth/google";
    } else {
      gcalBtn.textContent = "Calendar: Local";
      gcalBtn.className = "pill warn";
      gcalBtn.removeAttribute("href");
    }
  } catch {
    dbBadge.textContent = "CRM: Offline";
    gcalBtn.textContent = "Calendar: Offline";
  }
}

async function loadMeetings() {
  const res = await fetch("/api/meetings");
  const data = await res.json();
  meetingsBody.innerHTML = "";
  for (const m of data.meetings) {
    const tr = document.createElement("tr");
    const cancelBtn =
      m.status === "confirmed"
        ? `<button class="btn mini-danger" onclick="cancelMeeting(${m.id})">Cancel</button>`
        : "—";
    const meetCell = m.meet_link
      ? `<a href="${escapeHtml(m.meet_link)}" target="_blank" rel="noopener" style="color:#60a5fa;text-decoration:none;font-weight:600;">Join Meet ↗</a>`
      : "—";
    tr.innerHTML = `
      <td>#${m.id}</td>
      <td>${escapeHtml(m.caller_name)}</td>
      <td>${escapeHtml(m.caller_email)}</td>
      <td>${escapeHtml(m.title)}</td>
      <td>${escapeHtml(m.date)}</td>
      <td>${escapeHtml(m.time_slot)}</td>
      <td>${meetCell}</td>
      <td>${escapeHtml(m.status)}</td>
      <td>${cancelBtn}</td>
    `;
    meetingsBody.appendChild(tr);
  }
}

window.cancelMeeting = async (id) => {
  await fetch(`/api/meetings/${id}`, { method: "DELETE" });
  await loadMeetings();
};

async function handleDelegation(event) {
  const delegationId = event.delegation?.id || event.delegation_id || null;
  delegationCount += 1;
  metricDelegations.textContent = String(delegationCount);

  appendFeed(
    toolTraceEl,
    "delegate",
    "AGENT HANDOFF",
    "Routing request to specialist workflow..."
  );

  if (dc && dc.readyState === "open") {
    dc.send(
      JSON.stringify({
        type: "session.thinking.append",
        delegation_id: delegationId,
        content: "Checking CRM memory and calendar availability...",
      })
    );
  }

  try {
    const res = await fetch("/api/delegate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        delegation_id: delegationId,
        business_name: businessNameEl.value.trim() || "Apex AI Solutions",
        business_context: businessContextEl.value.trim(),
        transcript: transcriptHistory,
      }),
    });
    const data = await res.json();

    setStage(data.stage || "reception");
    metricAgent.textContent = data.active_agent || "Orchestrator";
    metricLatency.textContent = `${data.orchestrator_latency_ms} ms`;

    for (const tc of data.tool_calls || []) {
      appendFeed(
        toolTraceEl,
        "tool",
        `TOOL → ${tc.name} (${tc.latency_ms} ms)`,
        `ARGS: ${JSON.stringify(tc.args)}\nRESULT: ${JSON.stringify(tc.result)}`
      );
    }

    if (data.commentary) {
      appendFeed(toolTraceEl, "delegate", "VOICE RESPONSE", data.commentary);
      if (dc && dc.readyState === "open") {
        dc.send(
          JSON.stringify({
            type: "session.commentary.append",
            delegation_id: delegationId,
            content: data.commentary,
          })
        );
      }
    }

    await loadMeetings();
  } catch (err) {
    appendFeed(toolTraceEl, "tool", "ORCHESTRATOR ERROR", err.message);
  }
}

async function generatePostCallSummary() {
  if (transcriptHistory.length === 0) return;
  summaryCard.style.display = "block";
  summaryJson.textContent = "Generating structured CRM summary...";
  try {
    const res = await fetch("/api/calls/summarize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        business_name: businessNameEl.value.trim() || "Apex AI Solutions",
        transcript: transcriptHistory,
      }),
    });
    const data = await res.json();
    summaryJson.textContent = JSON.stringify(data.summary, null, 2);
    webhookBadge.textContent = `Webhook: ${data.webhook_status}`;
  } catch (err) {
    summaryJson.textContent = `Error: ${err.message}`;
  }
}

async function startCall() {
  setStatus("Connecting...", "connecting");
  callBtn.disabled = true;
  transcriptHistory = [];
  lastSpeaker = null;
  lastBubbleBody = null;
  delegationCount = 0;
  metricDelegations.textContent = "0";
  metricLatency.textContent = "-- ms";
  metricAgent.textContent = "Receptionist Triage";
  setStage("reception");
  summaryCard.style.display = "none";
  transcriptEl.innerHTML = "";
  toolTraceEl.innerHTML = "";

  try {
    pc = new RTCPeerConnection();
    pc.ontrack = (e) => {
      remoteAudio.srcObject = e.streams[0];
    };

    localStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    localStream.getTracks().forEach((t) => pc.addTrack(t, localStream));

    dc = pc.createDataChannel("oai-events");
    dc.onopen = () => {
      const biz = businessNameEl.value.trim() || "Apex AI Solutions";
      dc.send(
        JSON.stringify({
          type: "session.commentary.append",
          delegation_id: null,
          content: `The call just connected. Greet the caller warmly right now as Aria, the receptionist for ${biz}, and ask how you can help today.`,
        })
      );
    };
    dc.onmessage = async (e) => {
      const msg = JSON.parse(e.data);
      if (msg.type === "session.input_transcript.delta" && msg.delta) {
        appendDelta("user", "Caller", msg.delta);
      } else if (msg.type === "session.output_transcript.delta" && msg.delta) {
        appendDelta("agent", "Aria (Receptionist)", msg.delta);
      } else if (msg.type === "session.delegation.created") {
        await handleDelegation(msg);
      } else if (msg.type === "error") {
        appendFeed(toolTraceEl, "tool", "SESSION ERROR", JSON.stringify(msg.error || msg));
      }
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);

    const sessionRes = await fetch("/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sdp: offer.sdp,
        business_name: businessNameEl.value.trim() || "Apex AI Solutions",
        business_context: businessContextEl.value.trim(),
      }),
    });
    if (!sessionRes.ok) throw new Error(await sessionRes.text());
    const session = await sessionRes.json();

    const answerSdp = session.transport?.sdp || session.sdp;
    if (!answerSdp) throw new Error("No SDP answer returned from /session");
    await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });

    isCallActive = true;
    setStatus("Live", "live");
    startTimer();
    startAudioVisualizer(localStream);
    callBtn.textContent = "End Voice Call";
    callBtn.className = "btn danger";
  } catch (err) {
    console.error(err);
    appendFeed(toolTraceEl, "tool", "ERROR", err.message);
    stopCall(false);
  } finally {
    callBtn.disabled = false;
  }
}

async function stopCall(runSummary = true) {
  if (hangupTimer) {
    clearTimeout(hangupTimer);
    hangupTimer = null;
  }
  stopTimer();
  stopAudioVisualizer();
  if (dc) dc.close();
  if (pc) pc.close();
  if (localStream) localStream.getTracks().forEach((t) => t.stop());
  pc = null;
  dc = null;
  localStream = null;
  isCallActive = false;
  setStatus("Idle", "idle");
  callBtn.textContent = "Start Voice Call";
  callBtn.className = "btn primary";
  if (runSummary) {
    await generatePostCallSummary();
  }
}

callBtn.addEventListener("click", () => {
  if (isCallActive) stopCall(true);
  else startCall();
});

refreshBtn.addEventListener("click", loadMeetings);
loadSystemStatus();
loadMeetings();
