const state = { materialId: null, analysisId: null, reviewId: null, creativeId: null };

const notice = (message) => {
  const el = document.querySelector('#notice');
  el.textContent = message;
  el.classList.add('show');
  window.setTimeout(() => el.classList.remove('show'), 2800);
};

const enable = (selector) => {
  const section = document.querySelector(selector);
  section.classList.remove('disabled');
  section.querySelectorAll('input, textarea, button').forEach((control) => {
    control.disabled = false;
  });
};

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || '请求失败');
  return payload;
}

api('/api/health').then(() => {
  document.querySelector('#health').textContent = '本地服务正常';
}).catch(() => {
  document.querySelector('#health').textContent = '服务不可用';
});

document.querySelector('#upload-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    const form = new FormData();
    form.append('file', document.querySelector('#video-file').files[0]);
    const material = await api('/api/materials', { method: 'POST', body: form });
    state.materialId = material.id;
    const analysis = await api(`/api/materials/${material.id}/analysis`, { method: 'POST' });
    state.analysisId = analysis.id;
    const media = analysis.evidence.media;
    const mediaFacts = media.status === 'verified'
      ? JSON.stringify(media.ffprobe.format || {})
      : '媒体探测不可用';
    document.querySelector('#analysis-summary').textContent =
      `证据状态：${analysis.status}；SHA256：${analysis.evidence.sha256.slice(0, 16)}…；${mediaFacts}；未生成语义结论。`;
    enable('#review');
    notice('素材证据已保存，请进行人工复核');
  } catch (error) { notice(error.message); }
});

document.querySelector('#review-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!state.analysisId) return;
  try {
    const review = await api(`/api/analyses/${state.analysisId}/review`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        labels: {
          video_type: document.querySelector('#video-type').value,
          selling_point: document.querySelector('#selling-point').value,
        },
        note: document.querySelector('#review-note').value,
      }),
    });
    state.reviewId = review.id;
    enable('#creative');
    notice('人工复核版本已发布');
  } catch (error) { notice(error.message); }
});

document.querySelector('#creative-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!state.reviewId) return;
  try {
    const creative = await api(`/api/reviews/${state.reviewId}/creative`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        direction: document.querySelector('#direction').value,
        hook: document.querySelector('#hook').value,
        message: document.querySelector('#message').value,
        cta: document.querySelector('#cta').value,
      }),
    });
    state.creativeId = creative.id;
    const output = document.querySelector('#prompt-output');
    output.textContent = creative.prompt;
    output.style.display = 'block';
    enable('#generation');
    notice('创意提示词已形成并绑定复核来源');
  } catch (error) { notice(error.message); }
});

document.querySelector('#generate-button').addEventListener('click', async () => {
  if (!state.creativeId) return;
  try {
    const task = await api(`/api/creatives/${state.creativeId}/generate`, { method: 'POST' });
    document.querySelector('#generation-status').textContent =
      `任务状态：${task.status}。获得合规 Provider 后再接入真实生成。`;
  } catch (error) { notice(error.message); }
});
