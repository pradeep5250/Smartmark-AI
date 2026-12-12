/**
 * Focused Student Marks Portal: Shows ONLY the logged-in student's Total Marks, Percentage, and Subject-wise Marks
 */

(function () {
  let activeSheetId = null;
  let currentUser = null;
  let subjChart = null;

  async function loadSheets() {
    const sel = document.getElementById('stu-sheet-selector');
    if (!sel) return;
    const data = await apiFetch('/api/sheets');
    if (!data.sheets.length) {
      sel.innerHTML = '<option value="">No exams available</option>';
      return;
    }
    sel.innerHTML = data.sheets
      .map((s) => `<option value="${s.id}">${s.exam_name} (${s.semester})</option>`)
      .join('');
    if (!activeSheetId) activeSheetId = data.sheets[0].id;
    sel.value = activeSheetId;
  }

  async function loadMyMarks(sheetId = 'latest') {
    const data = await apiFetch(`/api/analytics/${sheetId}`);
    const emptyBox = document.getElementById('stu-empty-state');
    const contentBox = document.getElementById('stu-marks-content');

    if (data.empty || !data.my_record) {
      emptyBox.classList.remove('hidden');
      contentBox.classList.add('hidden');
      return;
    }

    emptyBox.classList.add('hidden');
    contentBox.classList.remove('hidden');

    activeSheetId = data.sheet_id;
    window.SmartMarksAssistant.setSheetId(activeSheetId);

    const rec = data.my_record;
    const passMark = data.pass_mark || 40;

    document.getElementById('stu-welcome').textContent = `${rec.student_name} (${rec.student_code})`;
    document.getElementById('stu-exam-meta').textContent = `${data.exam_name} • ${data.semester} • Pass Mark: ${passMark}`;
    document.getElementById('stu-total').textContent = `${rec.total}`;
    document.getElementById('stu-max-total').textContent = `Out of ${rec.max_total}`;
    document.getElementById('stu-pct').textContent = `${rec.average}%`;
    document.getElementById('stu-grade').textContent = rec.grade;
    document.getElementById('stu-status').innerHTML = rec.passed
      ? '<span class="badge badge-pass">PASS</span>'
      : '<span class="badge badge-fail">NEEDS SUPPORT</span>';

    const att = data.my_attendance;
    document.getElementById('stu-att').textContent = att ? `${att.percentage}%` : 'N/A';
    document.getElementById('stu-att-days').textContent = att ? `${att.attended_days} / ${att.total_days} days` : 'Not recorded';

    const entries = Object.entries(rec.scores || {});
    document.getElementById('stu-subjects-body').innerHTML = entries
      .map(([subj, score]) => {
        const ok = score >= passMark;
        return `
        <tr>
          <td><strong>${subj}</strong></td>
          <td class="mono">${score}</td>
          <td class="mono">100</td>
          <td><span class="badge ${ok ? 'badge-pass' : 'badge-fail'}">${ok ? 'Pass' : 'Below Pass'}</span></td>
        </tr>`;
      })
      .join('');

    const ctx = document.getElementById('stu-subj-chart');
    if (subjChart) subjChart.destroy();
    subjChart = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: entries.map(([s]) => s),
        datasets: [
          {
            label: 'My Score',
            data: entries.map(([, sc]) => sc),
            backgroundColor: entries.map(([, sc]) => (sc >= passMark ? '#2563eb' : '#dc2626')),
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, max: 100 } },
      },
    });
  }

  document.addEventListener('DOMContentLoaded', async () => {
    currentUser = await requireAuth(['student', 'admin']);
    if (!currentUser) return;
    window.SmartMarksAssistant.init();

    await loadSheets();
    await loadMyMarks(activeSheetId || 'latest');

    document.getElementById('stu-sheet-selector').onchange = (e) => {
      if (e.target.value) loadMyMarks(e.target.value);
    };

    document.getElementById('download-my-pdf').onclick = () => {
      const code = currentUser.student_code;
      if (!activeSheetId || !code) {
        return showToast('Student Code not linked to your account.');
      }
      window.open(
        `/api/reports/${activeSheetId}/student/${encodeURIComponent(code)}/pdf?token=${encodeURIComponent(getToken())}`,
        '_blank'
      );
    };
  });
})();
