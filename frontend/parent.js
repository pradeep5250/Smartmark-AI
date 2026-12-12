/**
 * Parent Portal Logic: Linked Children Only, Progress, Attendance & Alerts
 */

(function () {
  let children = [];
  let progChart = null;
  let activeChild = null;

  function renderChild(child) {
    activeChild = child;
    const alertsBox = document.getElementById('parent-alerts');
    if (!child) {
      alertsBox.innerHTML = '<div class="card">No children linked to your account yet. Please contact Admin.</div>';
      return;
    }

    alertsBox.innerHTML = (child.alerts || [])
      .map((a) => `<div class="badge badge-fail" style="padding:0.6rem 0.9rem;border-radius:10px;">⚠️ ${a}</div>`)
      .join('');

    const exams = child.progress?.exams || [];
    const latest = exams[exams.length - 1];
    document.getElementById('p-child-name').textContent = `${child.full_name} (${child.student_code || 'No Code'})`;
    document.getElementById('p-avg').textContent = latest ? `${latest.average}%` : '--';
    document.getElementById('p-att').textContent = child.attendance ? `${child.attendance.percentage}%` : 'N/A';
    document.getElementById('p-pred').textContent = child.progress?.prediction?.predicted_next_average !== null
      ? `${child.progress.prediction.predicted_next_average}%`
      : '--';

    const scoresBody = document.getElementById('parent-scores-body');
    scoresBody.innerHTML = latest
      ? Object.entries(latest.subjects)
          .map(([s, sc]) => `<tr><td><strong>${s}</strong></td><td class="mono">${sc}</td></tr>`)
          .join('')
      : '<tr><td colspan="2" style="color:var(--text-muted);">No exam records found.</td></tr>';

    const ctx = document.getElementById('parent-prog-chart');
    if (progChart) progChart.destroy();
    progChart = new Chart(ctx, {
      type: 'line',
      data: {
        labels: exams.map((e) => e.exam_name),
        datasets: [{ label: 'Average %', data: exams.map((e) => e.average), borderColor: '#1d4ed8', tension: 0.3 }],
      },
      options: { scales: { y: { min: 0, max: 100 } } },
    });
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const user = await requireAuth(['parent', 'admin']);
    if (!user) return;
    window.SmartMarksAssistant.init();

    const data = await apiFetch('/api/parent/children');
    children = data.children || [];
    const sel = document.getElementById('child-selector');
    if (!children.length) {
      sel.innerHTML = '<option value="">No linked children</option>';
      renderChild(null);
      return;
    }

    sel.innerHTML = children.map((c, i) => `<option value="${i}">${c.full_name} (${c.student_code || ''})</option>`).join('');
    sel.onchange = (e) => renderChild(children[parseInt(e.target.value, 10)]);
    renderChild(children[0]);

    document.getElementById('parent-pdf-btn').onclick = () => {
      if (!activeChild?.student_code) return showToast('No student code linked.');
      const latestExam = activeChild.progress?.exams?.slice(-1)[0];
      if (!latestExam) return showToast('No exam report available yet.');
      window.open(`/api/reports/${latestExam.sheet_id}/student/${encodeURIComponent(activeChild.student_code)}/pdf?token=${encodeURIComponent(getToken())}`, '_blank');
    };
  });
})();
