/**
 * Direct Gemini 4 Live Audio-to-Audio Streaming Client
 * - Captures mic with echoCancellation + noiseSuppression
 * - Resamples from hardware sampleRate (e.g., 48kHz/44.1kHz) to exact 16kHz Int16 PCM
 * - Plays 24kHz PCM audio on dedicated playback AudioContext
 * - Groups streaming transcripts into clean single bubbles per turn
 */

(function () {
  let ws = null;
  let micCtx = null;
  let playCtx = null;
  let mediaStream = null;
  let processor = null;
  let sourceNode = null;
  let nextPlayTime = 0;
  let isLive = false;
  let activeUserBubble = null;
  let activeAiBubble = null;

  function setStatus(text, active) {
    const statusEl = document.getElementById('voice-status-text');
    const btn = document.getElementById('live-voice-btn');
    if (statusEl) statusEl.textContent = text;
    if (btn) {
      btn.textContent = active ? '⏹ Stop Live' : '🎙️ Live Voice';
      btn.className = active ? 'btn btn-danger btn-sm' : 'btn btn-emerald btn-sm';
    }
    if (window.SmartMarks3D) window.SmartMarks3D.setVoiceOrbState(active, active ? 0.75 : 0);
  }

  function downsampleTo16k(float32Data, inputRate) {
    if (inputRate === 16000) return float32Data;
    const ratio = inputRate / 16000;
    const newLen = Math.max(1, Math.floor(float32Data.length / ratio));
    const result = new Float32Array(newLen);
    for (let i = 0; i < newLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(float32Data.length, Math.floor((i + 1) * ratio));
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j++) {
        sum += float32Data[j];
        count++;
      }
      result[i] = count > 0 ? sum / count : float32Data[start];
    }
    return result;
  }

  async function playPcm24k(arrayBuffer) {
    if (!playCtx) return;
    if (playCtx.state === 'suspended') await playCtx.resume();
    const int16 = new Int16Array(arrayBuffer);
    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 32768.0;
    }
    const buf = playCtx.createBuffer(1, float32.length, 24000);
    buf.getChannelData(0).set(float32);
    const src = playCtx.createBufferSource();
    src.buffer = buf;
    src.connect(playCtx.destination);
    const now = playCtx.currentTime;
    if (nextPlayTime < now) nextPlayTime = now;
    src.start(nextPlayTime);
    nextPlayTime += buf.duration;
    if (window.SmartMarks3D) window.SmartMarks3D.setVoiceOrbState(true, 1.0);
  }

  async function startLiveVoice() {
    const token = getToken();
    if (!token) return showToast('Please sign in first.');

    const lang = document.getElementById('ai-lang-select')?.value || 'English';
    const sheetId = window.SmartMarksAssistant ? window.SmartMarksAssistant.getSheetId() : 'latest';
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const wsUrl = `${proto}://${window.location.host}/ws/live/${encodeURIComponent(sheetId)}?lang=${encodeURIComponent(lang)}&token=${encodeURIComponent(token)}`;

    setStatus('Connecting to Gemini 4 Live...', true);
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });
      micCtx = new (window.AudioContext || window.webkitAudioContext)();
      playCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
      nextPlayTime = 0;
      activeUserBubble = null;
      activeAiBubble = null;
    } catch {
      setStatus('Microphone permission denied', false);
      showToast('Microphone access is required for Gemini 4 Live.');
      return;
    }

    ws = new WebSocket(wsUrl);
    ws.binaryType = 'arraybuffer';

    ws.onmessage = async (event) => {
      if (event.data instanceof ArrayBuffer) {
        await playPcm24k(event.data);
      } else if (typeof event.data === 'string') {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'status' && msg.status === 'connected') {
            isLive = true;
            setStatus(`Gemini 4 Live (${lang}) — Listening`, true);
            sourceNode = micCtx.createMediaStreamSource(mediaStream);
            processor = micCtx.createScriptProcessor(2048, 1, 1);
            const silentGain = micCtx.createGain();
            silentGain.gain.value = 0;
            const inRate = micCtx.sampleRate;
            processor.onaudioprocess = (e) => {
              if (!ws || ws.readyState !== WebSocket.OPEN) return;
              const raw = e.inputBuffer.getChannelData(0);
              const resampled = downsampleTo16k(raw, inRate);
              const pcm16 = new Int16Array(resampled.length);
              let energy = 0;
              for (let i = 0; i < resampled.length; i++) {
                const s = Math.max(-1, Math.min(1, resampled[i]));
                pcm16[i] = s * 0x7fff;
                energy += Math.abs(s);
              }
              const avgEnergy = energy / resampled.length;
              const aiSpeaking = playCtx && playCtx.currentTime < nextPlayTime;
              // Send silence frames instead of dropping packets so Gemini Live VAD stays continuous across turns
              if (aiSpeaking && avgEnergy < 0.08) {
                ws.send(new Int16Array(resampled.length).buffer);
                return;
              }
              if (window.SmartMarks3D && avgEnergy > 0.012) {
                window.SmartMarks3D.setVoiceOrbState(true, 0.9);
              }
              ws.send(pcm16.buffer);
            };
            sourceNode.connect(processor);
            processor.connect(silentGain);
            silentGain.connect(micCtx.destination);
          } else if (msg.type === 'user_transcript' && msg.text && window.SmartMarksAssistant) {
            if (!activeUserBubble) {
              activeUserBubble = window.SmartMarksAssistant.appendBubble('user', `🎙️ ${msg.text}`);
            } else {
              activeUserBubble.textContent = `🎙️ ${msg.text}`;
            }
          } else if (msg.type === 'transcript' && msg.text && window.SmartMarksAssistant) {
            activeUserBubble = null;
            if (!activeAiBubble) {
              activeAiBubble = window.SmartMarksAssistant.appendBubble('assistant', `🎙️ ${msg.text}`);
            } else {
              activeAiBubble.textContent = `🎙️ ${msg.text}`;
            }
            const box = document.getElementById('chat-messages');
            if (box) box.scrollTop = box.scrollHeight;
          } else if (msg.type === 'turn_complete') {
            activeUserBubble = null;
            activeAiBubble = null;
          } else if (msg.type === 'interrupted') {
            nextPlayTime = playCtx ? playCtx.currentTime : 0;
            activeAiBubble = null;
          } else if (msg.type === 'error') {
            showToast(msg.message, 6000);
            if (window.SmartMarksAssistant) {
              window.SmartMarksAssistant.appendBubble('assistant', `⚠️ ${msg.message}`);
            }
            stopLiveVoice();
          }
        } catch {
          // ignore
        }
      }
    };

    ws.onclose = () => {
      if (isLive) stopLiveVoice();
    };
    ws.onerror = () => {
      showToast('Gemini 4 Live WebSocket connection failed.');
      stopLiveVoice();
    };
  }

  function stopLiveVoice() {
    isLive = false;
    activeUserBubble = null;
    activeAiBubble = null;
    if (processor) { processor.disconnect(); processor = null; }
    if (sourceNode) { sourceNode.disconnect(); sourceNode = null; }
    if (mediaStream) { mediaStream.getTracks().forEach((t) => t.stop()); mediaStream = null; }
    if (ws) {
      try {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'stop' }));
        ws.close();
      } catch { /* ignore */ }
      ws = null;
    }
    if (micCtx) { micCtx.close().catch(() => {}); micCtx = null; }
    if (playCtx) { playCtx.close().catch(() => {}); playCtx = null; }
    setStatus('Gemini 4 Live ready', false);
  }

  document.addEventListener('DOMContentLoaded', () => {
    const btn = document.getElementById('live-voice-btn');
    if (btn) {
      btn.onclick = () => {
        if (isLive) stopLiveVoice();
        else startLiveVoice();
      };
    }
  });
})();
