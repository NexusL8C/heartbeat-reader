(() => {
  const cfg = window.VITALGUARD_CONFIG || {
    apiUrl: 'http://localhost:8000',
    wsUrl: 'ws://localhost:8000/ws',
    userId: 'demo-user',
  };

  const wsInput = document.getElementById('wsUrlInput');
  const connectBtn = document.getElementById('connectBtn');
  const printBtn = document.getElementById('printBtn');
  const refreshCloudBtn = document.getElementById('refreshCloudBtn');
  const runAiBtn = document.getElementById('runAiBtn');
  const statusDot = document.getElementById('statusDot');
  const statusText = document.getElementById('statusText');
  const alertBanner = document.getElementById('alert-banner');

  wsInput.value = cfg.wsUrl;

  // --- ECG Oscilloscope Canvas ---
  const ecgCanvas = document.getElementById('ecgCanvas');
  const ecgCtx = ecgCanvas.getContext('2d');
  const ECG_LEN = 750; // 3 seconds @ 250 Hz (live display)
  const AI_ECG_LEN = 2500; // 10 seconds @ 250 Hz (AI rhythm window)
  let ecgBuffer = new Array(ECG_LEN).fill(0);
  let aiEcgBuffer = [];
  let telemetryWindow = [];
  let ecgLeadsOff = false;

  function drawEcg() {
    const w = ecgCanvas.width;
    const h = ecgCanvas.height;
    ecgCtx.fillStyle = '#07111a';
    ecgCtx.fillRect(0, 0, w, h);

    // Medical grid
    for (let x = 0; x <= w; x += 20) {
      ecgCtx.strokeStyle = x % 100 === 0 ? '#1e3a4c' : '#102230';
      ecgCtx.lineWidth = x % 100 === 0 ? 1 : 0.6;
      ecgCtx.beginPath();
      ecgCtx.moveTo(x, 0);
      ecgCtx.lineTo(x, h);
      ecgCtx.stroke();
    }
    for (let y = 0; y <= h; y += 20) {
      ecgCtx.strokeStyle = y % 80 === 0 ? '#1e3a4c' : '#102230';
      ecgCtx.lineWidth = y % 80 === 0 ? 1 : 0.6;
      ecgCtx.beginPath();
      ecgCtx.moveTo(0, y);
      ecgCtx.lineTo(w, y);
      ecgCtx.stroke();
    }

    if (ecgLeadsOff) {
      ecgCtx.fillStyle = '#fbbf24';
      ecgCtx.font = 'bold 16px sans-serif';
      ecgCtx.textAlign = 'center';
      ecgCtx.fillText('ELECTRODES DISCONNECTED (AD8232 LO+/LO- ACTIVE)', w / 2, h / 2);
      return;
    }

    const midY = h * 0.56;
    const scaleY = h * 0.34;
    const stepX = w / (ecgBuffer.length - 1);

    ecgCtx.strokeStyle = '#10b981';
    ecgCtx.lineWidth = 2;
    ecgCtx.beginPath();
    for (let i = 0; i < ecgBuffer.length; i++) {
      const x = i * stepX;
      const y = Math.max(8, Math.min(h - 8, midY - ecgBuffer[i] * scaleY));
      if (i === 0) ecgCtx.moveTo(x, y);
      else ecgCtx.lineTo(x, y);
    }
    ecgCtx.stroke();
  }

  // --- BPM + SpO2 Chart.js ---
  const bpmChart = new Chart(document.getElementById('bpmChart').getContext('2d'), {
    type: 'line',
    data: {
      labels: [],
      datasets: [
        {
          label: 'Heart Rate (BPM)',
          data: [],
          borderColor: '#fb7185',
          backgroundColor: 'rgba(251, 113, 133, 0.12)',
          borderWidth: 2.5,
          tension: 0.3,
          pointRadius: 2,
          yAxisID: 'y',
        },
        {
          label: 'SpO2 (%)',
          data: [],
          borderColor: '#38bdf8',
          borderWidth: 2,
          tension: 0.3,
          pointRadius: 1.5,
          yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      animation: { duration: 150 },
      scales: {
        x: { grid: { color: '#1f2937' }, ticks: { color: '#64748b', maxTicksLimit: 8 } },
        y: { min: 35, max: 180, grid: { color: '#1f2937' }, ticks: { color: '#fb7185' } },
        y1: { min: 80, max: 100, position: 'right', grid: { drawOnChartArea: false }, ticks: { color: '#38bdf8' } },
      },
      plugins: { legend: { labels: { color: '#cbd5e1' } } },
    },
  });

  // --- Alert Table ---
  const alertsList = [];
  function renderAlerts() {
    const tbody = document.getElementById('alertsBody');
    if (!alertsList.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="card-sub">No alerts recorded yet.</td></tr>';
      return;
    }
    tbody.innerHTML = alertsList
      .slice(0, 20)
      .map((a) => {
        const t = new Date((a.timestamp || Date.now() / 1000) * 1000).toLocaleTimeString();
        return `<tr>
          <td>${t}</td>
          <td><strong>${a.type}</strong></td>
          <td><span class="sev-pill sev-${a.severity}">${a.severity}</span></td>
          <td>${a.message || ''}</td>
        </tr>`;
      })
      .join('');
  }

  // --- Update UI from Live Telemetry ---
  function handleTelemetry(d) {
    telemetryWindow.push(d);
    if (telemetryWindow.length > 30) telemetryWindow.shift();
    document.getElementById('val-bpm').textContent = d.bpm ?? '--';
    document.getElementById('sub-bpm').textContent = `PPG ${d.bpmPpg ?? '--'} · ECG ${d.bpmEcg || '--'} · HRV ${d.hrvRmssd || '--'} ms`;

    document.getElementById('val-spo2').textContent = d.spo2 !== undefined ? `${d.spo2}%` : '--';
    document.getElementById('sub-spo2').textContent = d.fingerPresent ? 'Finger detected · MAX30100' : 'Place finger on sensor';

    document.getElementById('val-temp').textContent =
      d.tempBodyC !== null && d.tempBodyC !== undefined ? `${Number(d.tempBodyC).toFixed(1)}°C` : '--';
    document.getElementById('sub-temp').textContent =
      d.tempAmbientC !== null && d.tempAmbientC !== undefined
        ? `Ambient ${Number(d.tempAmbientC).toFixed(1)}°C · MLX90614`
        : 'MLX90614 IR';

    document.getElementById('val-posture').textContent = (d.posture || '--').replace('_', ' ');
    document.getElementById('sub-posture').textContent = d.motionArtifact
      ? 'High motion (artifact flag)'
      : `Activity ${Number(d.activityLevel || 0).toFixed(2)}g · MPU-6500`;

    document.getElementById('scenario-badge').textContent = `Mode: ${d.scenario || 'LIVE'}`;

    document.getElementById('card-hr').classList.toggle('critical', Boolean(d.anaphylaxisAlert || (d.alerts || []).includes('TACHYCARDIA')));
    document.getElementById('card-spo2').classList.toggle('critical', (d.alerts || []).includes('HYPOXIA'));
    document.getElementById('card-temp').classList.toggle('critical', (d.alerts || []).includes('FEVER') || (d.alerts || []).includes('HYPOTHERMIA'));
    document.getElementById('card-posture').classList.toggle('critical', Boolean(d.fallDetected));

    if ((d.alerts || []).length > 0) {
      alertBanner.style.display = 'block';
      alertBanner.textContent = d.anaphylaxisAlert
        ? 'EMERGENCY: SUSPECTED ANAPHYLACTIC SHOCK (HIGH HR + LOW SpO2)'
        : d.fallDetected
        ? 'EMERGENCY: FALL DETECTED BY MPU-6500'
        : `ACTIVE ALERTS: ${d.alerts.join(' · ')}`;
    } else {
      alertBanner.style.display = 'none';
    }

    const label = new Date().toTimeString().split(' ')[0];
    bpmChart.data.labels.push(label);
    bpmChart.data.datasets[0].data.push(d.bpm || 0);
    bpmChart.data.datasets[1].data.push(d.spo2 || 0);
    if (bpmChart.data.labels.length > 45) {
      bpmChart.data.labels.shift();
      bpmChart.data.datasets[0].data.shift();
      bpmChart.data.datasets[1].data.shift();
    }
    bpmChart.update();
  }

  function handleEcg(d) {
    ecgLeadsOff = Boolean(d.leadsOff);
    const samples = d.samplesMv || [];
    if (samples.length) {
      ecgBuffer = ecgBuffer.concat(ecgLeadsOff ? samples.map(() => 0) : samples).slice(-ECG_LEN);
      if (!ecgLeadsOff) {
        aiEcgBuffer = aiEcgBuffer.concat(samples).slice(-AI_ECG_LEN);
      }
    }
    document.getElementById('ecg-status').textContent = ecgLeadsOff
      ? 'LEADS OFF'
      : `${d.sampleRateHz || 250} Hz · 50 Hz Notch`;
    drawEcg();
  }

  function renderAiResult(res) {
    if (!res || !res.risk || !res.ecg) return;
    const scoreEl = document.getElementById('ai-risk-score');
    scoreEl.textContent = `${res.risk.riskScore} / 100 (${res.risk.riskLevel})`;
    scoreEl.style.color =
      res.risk.riskLevel === 'HIGH'
        ? '#ef4444'
        : res.risk.riskLevel === 'ELEVATED'
        ? '#f97316'
        : res.risk.riskLevel === 'MODERATE'
        ? '#fbbf24'
        : '#10b981';

    document.getElementById('ai-risk-cond').textContent = (res.risk.predictedCondition || '').replace(/_/g, ' ');
    document.getElementById('ai-ecg-class').textContent = (res.ecg.rhythmClass || '--').replace(/_/g, ' ');
    document.getElementById('ai-ecg-meta').textContent =
      `Confidence ${Math.round((res.ecg.confidence || 0) * 100)}% · SQI ${Math.round((res.ecg.signalQuality || 0) * 100)}% (${res.ecg.modelBackend || ''})`;

    document.getElementById('ai-headline').textContent = res.insight?.headline || 'Assessment Complete';
    document.getElementById('ai-summary').textContent = res.insight?.summary || '';
    const factors = (res.risk.topFactors || []).map((f) => `• ${f}`).join('   ');
    document.getElementById('ai-factors').textContent = factors ? `Key Drivers: ${factors}` : '';
    document.getElementById('ai-disclaimer').textContent = res.disclaimer || '';
  }

  async function runAiAnalysis() {
    const base = cfg.apiUrl.replace(/\/$/, '');
    runAiBtn.disabled = true;
    runAiBtn.textContent = 'Analyzing...';
    try {
      const resp = await fetch(`${base}/ai/analyze`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-User-Id': cfg.userId },
        body: JSON.stringify({
          telemetryWindow,
          ecgSamplesMv: aiEcgBuffer.length ? aiEcgBuffer : ecgBuffer,
          ecgSampleRateHz: 250,
          leadsOff: ecgLeadsOff,
        }),
      });
      if (resp.ok) {
        renderAiResult(await resp.json());
      }
    } catch {
      document.getElementById('ai-headline').textContent = 'Could not reach Cloud AI endpoint (/ai/analyze)';
    } finally {
      runAiBtn.disabled = false;
      runAiBtn.textContent = 'Run AI Analysis';
    }
  }

  // --- Cloud REST Fetch (Profile, Body Measurements, Alerts) ---
  async function loadCloudProfile() {
    const base = cfg.apiUrl.replace(/\/$/, '');
    const headers = { 'X-User-Id': cfg.userId };
    try {
      const [profRes, measRes, alertsRes] = await Promise.all([
        fetch(`${base}/profile`, { headers }),
        fetch(`${base}/measurements`, { headers }),
        fetch(`${base}/alerts`, { headers }),
      ]);
      if (profRes.ok) {
        const p = await profRes.json();
        document.getElementById('patient-name').textContent = `${p.fullName || 'Patient'} (${p.bloodType || '--'})`;
        document.getElementById('patient-allergies').textContent = `Allergies: ${(p.allergies || []).join(', ') || 'None'}`;
      }
      if (measRes.ok) {
        const { items } = await measRes.json();
        const m = items && items[0];
        if (m) {
          const hm = m.heightCm / 100;
          const bmi = hm > 0 ? (m.weightKg / (hm * hm)).toFixed(1) : '--';
          const whtr = m.waistCm && m.heightCm ? (m.waistCm / m.heightCm).toFixed(2) : '--';
          document.getElementById('m-hw').textContent = `${m.heightCm} cm / ${m.weightKg} kg`;
          document.getElementById('m-bmi').textContent = bmi;
          document.getElementById('m-whtr').textContent = `${m.waistCm ?? '--'} cm (${whtr})`;
          document.getElementById('m-rhr').textContent = m.restingHr ? `${m.restingHr} BPM` : '--';
        }
      }
      if (alertsRes.ok) {
        const { items } = await alertsRes.json();
        alertsList.length = 0;
        alertsList.push(...(items || []));
        renderAlerts();
      }
    } catch {
      // Offline / custom WS-only mode
    }
  }

  // --- WebSocket Connection ---
  let ws = null;
  function connectWs(url) {
    if (ws) {
      try { ws.close(); } catch {}
    }
    statusDot.classList.remove('ok');
    statusText.textContent = 'Connecting...';
    ws = new WebSocket(url);

    ws.onopen = () => {
      statusDot.classList.add('ok');
      statusText.textContent = 'Live Connected';
    };
    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === 'telemetry') handleTelemetry(msg.data);
        else if (msg.type === 'ecg') handleEcg(msg.data);
        else if (msg.type === 'alert') {
          alertsList.unshift(msg.data);
          renderAlerts();
        } else if (msg.type === 'ai_insight') {
          renderAiResult(msg.data);
        }
      } catch {}
    };
    ws.onerror = () => {
      statusDot.classList.remove('ok');
      statusText.textContent = 'Connection Error';
    };
    ws.onclose = () => {
      statusDot.classList.remove('ok');
      statusText.textContent = 'Disconnected';
    };
  }

  connectBtn.addEventListener('click', () => connectWs(wsInput.value.trim()));
  refreshCloudBtn.addEventListener('click', loadCloudProfile);
  printBtn.addEventListener('click', () => window.print());
  if (runAiBtn) runAiBtn.addEventListener('click', runAiAnalysis);

  drawEcg();
  loadCloudProfile();
  connectWs(wsInput.value.trim());
})();
