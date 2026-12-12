/**
 * Teacher Dashboard Logic: Tabbed Workspace, Drag & Drop Upload, Charts, Heatmap, Predictions & Reports
 */

(function () {
  let currentClassId = null;
  let currentSheetId = null;
  let distChart = null;
  let subjChart = null;
  let attChart = null;
  let studentEmailByCode = {};
  let studentPwByCode = {};
  let attendanceByCode = {};

  function switchView(viewId) {
    document.querySelectorAll('.tab-btn[data-tview]').forEach((b) => {
      b.classList.toggle('active', b.dataset.tview === viewId);
    });
    document.querySelectorAll('.teacher-view').forEach((sec) => {
      sec.classList.toggle('hidden', sec.id !== viewId);
    });
  }

  function bindDropzoneLabel(inputId, labelId) {
    const inp = document.getElementById(inputId);
    const lbl = document.getElementById(labelId);
    if (!inp || !lbl) return;
    inp.onchange = () => {
      if (inp.files && inp.files[0]) {
        lbl.textContent = `Selected: ${inp.files[0].name}`;
      }
    };
  }

  async function loadClassesList() {
    const sel = document.getElementById('class-selector');
    if (!sel) return;
    const data = await apiFetch('/api/classes');
    const classes = data.classes || [];
    if (!classes.length) {
      sel.innerHTML = '<option value="">Default Class</option>';
      currentClassId = null;
      return;
    }
    sel.innerHTML = classes
      .map((c) => `<option value="${c.id}">${c.classroom_code || '001'} • ${c.name} • ${c.degree || 'B.E.'} (${c.semester})</option>`)
      .join('');
    if (!currentClassId || !classes.some((c) => String(c.id) === String(currentClassId))) {
      currentClassId = classes[0].id;
    }
    sel.value = String(currentClassId);
  }

  async function loadSheetsList() {
    const sel = document.getElementById('sheet-selector');
    if (!sel) return;
    const qs = currentClassId ? `?class_id=${encodeURIComponent(currentClassId)}` : '';
    const data = await apiFetch(`/api/sheets${qs}`);
    if (!data.sheets.length) {
      sel.innerHTML = '<option value="">No sheets in this class</option>';
      currentSheetId = null;
      return;
    }
    sel.innerHTML = data.sheets
      .map((s) => `<option value="${s.id}">${s.exam_name} (${s.semester})</option>`)
      .join('');
    if (!currentSheetId || !data.sheets.some((s) => s.id === currentSheetId)) {
      currentSheetId = data.sheets[0].id;
    }
    sel.value = currentSheetId;
  }

  function clearDashboardForEmptyClass() {
    document.getElementById('kpi-total').textContent = '0';
    document.getElementById('kpi-avg').textContent = '--';
    document.getElementById('kpi-range').textContent = 'Upload CSV for this class';
    document.getElementById('kpi-pass').textContent = '--';
    document.getElementById('kpi-weak').textContent = '--';
    document.getElementById('subject-gaps-body').innerHTML = '';
    document.getElementById('heatmap-table').innerHTML = '<tr><td style="color:var(--text-muted);">No grade sheet uploaded for this class yet.</td></tr>';
    document.getElementById('pred-body').innerHTML = '';
    document.getElementById('leaderboard-body').innerHTML = '';
  }

  async function loadAnalytics(sheetId = 'latest') {
    if (!sheetId) {
      clearDashboardForEmptyClass();
      await loadAttendanceTable();
      return;
    }
    const data = await apiFetch(`/api/analytics/${sheetId}`);
    const statusBadge = document.getElementById('active-sheet-status');
    if (data.empty) {
      clearDashboardForEmptyClass();
      if (statusBadge) {
        statusBadge.textContent = 'No grade sheet loaded yet';
        statusBadge.classList.remove('hidden');
      }
      return;
    }
    currentSheetId = data.sheet_id;
    if (window.SmartMarksAssistant) window.SmartMarksAssistant.setSheetId(currentSheetId);
    if (statusBadge) {
      statusBadge.textContent = `${data.exam_name} • ${data.semester}`;
      statusBadge.classList.remove('hidden');
    }

    const { summary, attendance, predictions } = data;
    const k = summary.kpis;
    document.getElementById('kpi-total').textContent = k.total_students;
    document.getElementById('kpi-avg').textContent = `${k.class_average}%`;
    document.getElementById('kpi-range').textContent = `High ${k.highest_average}% • Low ${k.lowest_average}%`;
    document.getElementById('kpi-pass').textContent = `${k.overall_pass_rate}%`;
    document.getElementById('kpi-passmark').textContent = `Pass mark: ${k.pass_mark}`;
    document.getElementById('kpi-weak').textContent = k.weakest_subject;
    document.getElementById('kpi-weak-avg').textContent = `Avg: ${k.weakest_subject_avg}%`;

    renderCharts(summary, attendance);
    renderSubjectGaps(summary.subjects || []);
    await loadAttendanceTable();
    renderHeatmap(summary.subjects || [], summary.heatmap || []);
    renderPredictions(predictions?.students || []);
    renderLeaderboard(summary.leaderboard || []);
  }

  function renderCharts(summary, attendance) {
    const distCtx = document.getElementById('dist-chart');
    if (distChart) distChart.destroy();
    distChart = new Chart(distCtx, {
      type: 'bar',
      data: {
        labels: summary.distribution.map((d) => d.bucket),
        datasets: [{ label: 'Students', data: summary.distribution.map((d) => d.count), backgroundColor: '#2563eb', borderRadius: 6 }],
      },
      options: { responsive: true, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
    });

    const subjCtx = document.getElementById('subject-chart');
    if (subjChart) subjChart.destroy();
    subjChart = new Chart(subjCtx, {
      type: 'bar',
      data: {
        labels: summary.subjects.map((s) => s.subject),
        datasets: [
          { label: 'Mean %', data: summary.subjects.map((s) => s.mean), backgroundColor: '#1d4ed8', borderRadius: 6 },
          { label: 'Pass Rate %', data: summary.subjects.map((s) => s.pass_rate), backgroundColor: '#059669', borderRadius: 6 },
        ],
      },
      options: { responsive: true, scales: { y: { beginAtZero: true, max: 100 } } },
    });

    const corrBadge = document.getElementById('corr-badge');
    if (corrBadge) corrBadge.textContent = `r = ${attendance?.correlation ?? 'N/A'}`;
    const attCtx = document.getElementById('att-chart');
    if (attChart) attChart.destroy();
    attChart = new Chart(attCtx, {
      type: 'scatter',
      data: {
        datasets: [
          {
            label: 'Attendance % vs Avg Marks %',
            data: (attendance?.points || []).map((p) => ({ x: p.attendance_pct, y: p.average_marks })),
            backgroundColor: '#059669',
            pointRadius: 5,
          },
        ],
      },
      options: {
        responsive: true,
        scales: {
          x: { title: { display: true, text: 'Attendance %' }, min: 0, max: 100 },
          y: { title: { display: true, text: 'Average Marks %' }, min: 0, max: 100 },
        },
      },
    });
  }

  function renderSubjectGaps(subjects) {
    const body = document.getElementById('subject-gaps-body');
    body.innerHTML = subjects
      .map(
        (s) => `
      <tr>
        <td><strong>${s.subject}</strong></td>
        <td class="mono">${s.mean}%</td>
        <td class="mono">${s.pass_rate}%</td>
        <td class="mono">${s.pass_count} / ${s.fail_count}</td>
        <td><span class="badge ${s.gap_vs_class < 0 ? 'badge-fail' : 'badge-pass'}">${s.gap_vs_class >= 0 ? '+' : ''}${s.gap_vs_class}%</span></td>
      </tr>`
      )
      .join('');
  }

  async function loadAttendanceTable() {
    const body = document.getElementById('teacher-att-body');
    if (!body) return;
    try {
      const qs = currentClassId ? `?class_id=${encodeURIComponent(currentClassId)}` : '';
      const data = await apiFetch(`/api/attendance${qs}`);
      const rows = data.records || [];
      attendanceByCode = {};
      rows.forEach((r) => {
        attendanceByCode[r.student_code.toUpperCase()] = r;
      });
      if (!rows.length) {
        body.innerHTML = '<tr><td colspan="6" style="color:var(--text-muted);">No attendance records uploaded yet.</td></tr>';
        return;
      }
      body.innerHTML = rows
        .map(
          (r) => `
        <tr>
          <td class="mono">${r.student_code}</td>
          <td><strong>${r.student_name}</strong></td>
          <td class="mono">${r.attended_days} / ${r.total_days}</td>
          <td class="mono"><strong>${r.percentage}%</strong></td>
          <td><span class="badge ${r.low_attendance ? 'badge-fail' : 'badge-pass'}">${r.low_attendance ? 'Low (<75%)' : 'Good'}</span></td>
          <td><button class="btn btn-sm edit-att-btn" data-code="${r.student_code}" data-name="${r.student_name}" data-att="${r.attended_days}" data-tot="${r.total_days}">Edit</button></td>
        </tr>`
        )
        .join('');

      body.querySelectorAll('.edit-att-btn').forEach((btn) => {
        btn.onclick = async () => {
          const att = prompt(`Attended days for ${btn.dataset.name}:`, btn.dataset.att);
          if (att === null) return;
          const tot = prompt(`Total days for ${btn.dataset.name}:`, btn.dataset.tot);
          if (tot === null) return;
          try {
            const res = await apiFetch(`/api/attendance/${encodeURIComponent(btn.dataset.code)}`, {
              method: 'PATCH',
              body: JSON.stringify({
                student_name: btn.dataset.name,
                attended_days: parseInt(att, 10) || 0,
                total_days: Math.max(parseInt(tot, 10) || 1, 1),
              }),
            });
            showToast(`Attendance updated to ${res.percentage}%`);
            await loadAnalytics(currentSheetId || 'latest');
          } catch (err) {
            showToast(err.message);
          }
        };
      });
    } catch {
      // ignore
    }
  }

  function renderHeatmap(subjects, rows) {
    const table = document.getElementById('heatmap-table');
    if (!rows.length) {
      table.innerHTML = '<tr><td style="color:var(--text-muted);">No student heatmap data available.</td></tr>';
      return;
    }
    const headers = subjects.map((s) => `<th>${s.subject}</th>`).join('');
    const bodyRows = rows
      .map((r) => {
        const cells = r.cells
          .map((c) => `<td><span class="hm-cell hm-${c.status}">${c.score}</span></td>`)
          .join('');
        const att = attendanceByCode[r.student_code.toUpperCase()];
        const attBadge = att
          ? `<span class="badge ${att.low_attendance ? 'badge-fail' : 'badge-pass'} mono">${att.percentage}%</span>`
          : '<span style="color:var(--text-muted);">--</span>';
        const scoresJson = encodeURIComponent(JSON.stringify(Object.fromEntries(r.cells.map((c) => [c.subject, c.score]))));
        return `<tr>
          <td><strong>${r.student_name}</strong> <span class="mono" style="font-size:0.75rem;color:var(--text-muted);">${r.student_code}</span> ${r.needs_support ? '<span class="badge badge-fail">Support</span>' : ''}</td>
          ${cells}
          <td>${attBadge}</td>
          <td>
            <div style="display:flex;gap:0.35rem;align-items:center;">
              <button class="btn btn-sm edit-sheet-stu-btn" data-code="${r.student_code}" data-name="${r.student_name}" data-scores="${scoresJson}">Edit</button>
              <button class="btn btn-danger btn-sm del-sheet-stu-btn" data-code="${r.student_code}">Delete</button>
            </div>
          </td>
        </tr>`;
      })
      .join('');
    table.innerHTML = `<thead><tr><th>Student</th>${headers}<th>Attendance</th><th>Actions</th></tr></thead><tbody>${bodyRows}</tbody>`;

    table.querySelectorAll('.edit-sheet-stu-btn').forEach((btn) => {
      btn.onclick = () => {
        const code = btn.dataset.code;
        const scores = JSON.parse(decodeURIComponent(btn.dataset.scores));
        document.getElementById('ess-orig-code').value = code;
        document.getElementById('ess-name').value = btn.dataset.name;
        document.getElementById('ess-code').value = code;
        document.getElementById('ess-email').value = studentEmailByCode[code.toUpperCase()] || `${code.toLowerCase()}@smartmarks.ai`;
        document.getElementById('ess-pass').value = studentPwByCode[code.toUpperCase()] || 'Student@123';

        const att = attendanceByCode[code.toUpperCase()];
        const attInp = document.getElementById('ess-att-days');
        const totInp = document.getElementById('ess-tot-days');
        const prevBadge = document.getElementById('ess-att-preview');
        attInp.value = att ? att.attended_days : 90;
        totInp.value = att ? att.total_days : 100;
        const syncAttPreview = () => {
          const a = parseFloat(attInp.value || '0');
          const t = Math.max(parseFloat(totInp.value || '1'), 1);
          prevBadge.textContent = `${((a / t) * 100).toFixed(1)}%`;
        };
        attInp.oninput = syncAttPreview;
        totInp.oninput = syncAttPreview;
        syncAttPreview();

        document.getElementById('ess-marks-grid').innerHTML = Object.entries(scores)
          .map(
            ([subj, val]) => `
            <div>
              <label style="font-size:0.76rem;font-weight:600;">${subj}</label>
              <input class="input ess-score-input" data-subj="${subj}" type="number" min="0" max="100" step="0.5" value="${val}" required />
            </div>`
          )
          .join('');
        document.getElementById('edit-sheet-student-modal').classList.remove('hidden');
      };
    });

    table.querySelectorAll('.del-sheet-stu-btn').forEach((btn) => {
      btn.onclick = async () => {
        await apiFetch(`/api/sheets/${currentSheetId}/students/${encodeURIComponent(btn.dataset.code)}`, { method: 'DELETE' });
        showToast('Student removed from grade sheet.');
        await loadAnalytics(currentSheetId);
      };
    });
  }

  function renderPredictions(students) {
    const body = document.getElementById('pred-body');
    body.innerHTML = students
      .map(
        (s) => `
      <tr>
        <td><strong>${s.student_name}</strong></td>
        <td class="mono">${s.current_average}%</td>
        <td class="mono">${s.predicted_next_average ?? '--'}%</td>
        <td><span class="badge ${s.trend === 'improving' ? 'badge-pass' : s.trend === 'declining' ? 'badge-fail' : 'badge-info'}">${s.trend}</span></td>
        <td>${s.at_risk ? '<span class="badge badge-fail">At Risk</span>' : '<span class="badge badge-pass">On Track</span>'}</td>
      </tr>`
      )
      .join('');
  }

  function renderLeaderboard(rows) {
    const body = document.getElementById('leaderboard-body');
    const token = getToken();
    body.innerHTML = rows
      .map(
        (s) => `
      <tr>
        <td class="mono"><strong>#${s.rank}</strong></td>
        <td>${s.student_name}</td>
        <td class="mono">${s.average}%</td>
        <td><span class="badge badge-info">${s.grade}</span></td>
        <td class="mono">${s.percentile}%</td>
        <td><a class="btn btn-sm" href="/api/reports/${currentSheetId}/student/${encodeURIComponent(s.student_code)}/pdf?token=${encodeURIComponent(token)}" target="_blank">PDF</a></td>
      </tr>`
      )
      .join('');
  }

  async function loadTeacherStudents() {
    const body = document.getElementById('teacher-students-body');
    if (!body) return;
    try {
      const qs = currentClassId ? `?class_id=${encodeURIComponent(currentClassId)}` : '';
      const data = await apiFetch(`/api/teacher/students${qs}`);
      const rows = data.students || [];
      studentEmailByCode = {};
      studentPwByCode = {};
      rows.forEach((s) => {
        if (s.student_code) {
          studentEmailByCode[s.student_code.toUpperCase()] = s.email;
          studentPwByCode[s.student_code.toUpperCase()] = s.password_plain || 'Student@123';
        }
      });
      if (!rows.length) {
        body.innerHTML = '<tr><td colspan="6" style="color:var(--text-muted);">No students registered yet.</td></tr>';
        return;
      }
      body.innerHTML = rows
        .map(
          (s) => `
        <tr>
          <td><strong>${s.full_name}</strong></td>
          <td class="mono">${s.student_code || '--'}</td>
          <td class="mono" style="font-size:0.8rem;">${s.email}</td>
          <td class="mono" style="font-size:0.8rem;">${s.password_plain || '••••••'}</td>
          <td><span class="badge ${s.is_active ? 'badge-pass' : 'badge-fail'}">${s.is_active ? 'Active' : 'Suspended'}</span></td>
          <td>
            <div style="display:flex;gap:0.35rem;align-items:center;">
              <button class="btn btn-sm edit-stu-btn" data-id="${s.id}" data-name="${s.full_name}" data-code="${s.student_code || ''}" data-email="${s.email}" data-pw="${s.password_plain || ''}" data-active="${s.is_active}">Edit</button>
              <button class="btn btn-danger btn-sm del-stu-btn" data-id="${s.id}">Delete</button>
            </div>
          </td>
        </tr>`
        )
        .join('');

      body.querySelectorAll('.edit-stu-btn').forEach((btn) => {
        btn.onclick = () => {
          document.getElementById('es-id').value = btn.dataset.id;
          document.getElementById('es-name').value = btn.dataset.name;
          document.getElementById('es-code').value = btn.dataset.code;
          document.getElementById('es-email').value = btn.dataset.email;
          document.getElementById('es-pass').value = btn.dataset.pw || '';
          document.getElementById('es-active').value = btn.dataset.active;
          document.getElementById('edit-student-modal').classList.remove('hidden');
        };
      });

      body.querySelectorAll('.del-stu-btn').forEach((btn) => {
        btn.onclick = async () => {
          await apiFetch(`/api/teacher/students/${btn.dataset.id}`, { method: 'DELETE' });
          showToast('Student deleted.');
          loadTeacherStudents();
        };
      });
    } catch {
      // ignore
    }
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const user = await requireAuth(['teacher', 'admin']);
    if (!user) return;
    window.SmartMarksAssistant.init();

    document.querySelectorAll('.tab-btn[data-tview]').forEach((btn) => {
      btn.onclick = () => switchView(btn.dataset.tview);
    });

    bindDropzoneLabel('grade-file', 'grade-file-label');
    bindDropzoneLabel('att-file', 'att-file-label');
    bindDropzoneLabel('bulk-student-file', 'bulk-file-label');

    if (!user.permissions?.can_upload_sheets && user.role !== 'admin') {
      document.getElementById('teacher-upload-section')?.classList.add('hidden');
    }

    await loadClassesList();
    await loadSheetsList();
    await loadAnalytics(currentSheetId || '');
    await loadTeacherStudents();

    document.getElementById('class-selector').onchange = async (e) => {
      currentClassId = e.target.value ? parseInt(e.target.value, 10) : null;
      currentSheetId = null;
      await loadSheetsList();
      await loadAnalytics(currentSheetId || '');
      await loadTeacherStudents();
    };

    document.getElementById('open-add-class-btn').onclick = () => {
      document.getElementById('add-class-modal').classList.remove('hidden');
    };
    document.getElementById('close-add-class-modal').onclick = () => {
      document.getElementById('add-class-modal').classList.add('hidden');
    };
    document.getElementById('add-class-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch('/api/teacher/classes', {
          method: 'POST',
          body: JSON.stringify({
            classroom_code: document.getElementById('nc-code').value.trim(),
            degree: document.getElementById('nc-degree').value,
            class_name: document.getElementById('nc-name').value.trim(),
            semester: document.getElementById('nc-sem').value,
            department_name: document.getElementById('nc-dept').value.trim(),
          }),
        });
        currentClassId = res.id;
        document.getElementById('add-class-modal').classList.add('hidden');
        e.target.reset();
        showToast(`Class "${res.name}" created!`);
        await loadClassesList();
        await loadSheetsList();
        await loadAnalytics(currentSheetId || '');
        await loadTeacherStudents();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('open-add-subj-btn').onclick = async () => {
      if (!currentSheetId) return showToast('Upload a grade sheet for this class first.');
      const subj = prompt('Enter new subject name (e.g., Biology):');
      if (!subj || !subj.trim()) return;
      const defScore = prompt(`Default score for ${subj.trim()} (0-100):`, '0');
      try {
        await apiFetch(`/api/sheets/${currentSheetId}/subjects`, {
          method: 'POST',
          body: JSON.stringify({ subject_name: subj.trim(), default_score: parseFloat(defScore || '0') || 0 }),
        });
        showToast(`Subject "${subj.trim()}" added!`);
        await loadAnalytics(currentSheetId);
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('open-rename-subj-btn').onclick = async () => {
      if (!currentSheetId) return showToast('Upload a grade sheet for this class first.');
      const oldName = prompt('Enter existing subject name to rename:');
      if (!oldName || !oldName.trim()) return;
      const newName = prompt(`Enter new name for "${oldName.trim()}":`);
      if (!newName || !newName.trim()) return;
      try {
        await apiFetch(`/api/sheets/${currentSheetId}/subjects`, {
          method: 'PATCH',
          body: JSON.stringify({ old_name: oldName.trim(), new_name: newName.trim() }),
        });
        showToast(`Renamed "${oldName.trim()}" to "${newName.trim()}"!`);
        await loadAnalytics(currentSheetId);
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('ess-add-subj-btn').onclick = () => {
      const sName = document.getElementById('ess-new-subj').value.trim();
      const sVal = parseFloat(document.getElementById('ess-new-score').value || '0') || 0;
      if (!sName) return showToast('Enter a subject name.');
      const grid = document.getElementById('ess-marks-grid');
      const div = document.createElement('div');
      div.innerHTML = `<label style="font-size:0.76rem;font-weight:600;">${sName}</label><input class="input ess-score-input" data-subj="${sName}" type="number" min="0" max="100" step="0.5" value="${sVal}" required />`;
      grid.appendChild(div);
      document.getElementById('ess-new-subj').value = '';
      document.getElementById('ess-new-score').value = '0';
    };

    document.getElementById('close-edit-stu-modal').onclick = () => {
      document.getElementById('edit-student-modal').classList.add('hidden');
    };

    document.getElementById('edit-student-form').onsubmit = async (e) => {
      e.preventDefault();
      const id = document.getElementById('es-id').value;
      const body = {
        full_name: document.getElementById('es-name').value.trim(),
        student_code: document.getElementById('es-code').value.trim() || null,
        email: document.getElementById('es-email').value.trim(),
        is_active: document.getElementById('es-active').value === 'true',
      };
      const pw = document.getElementById('es-pass').value;
      if (pw) body.password = pw;
      try {
        await apiFetch(`/api/teacher/students/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
        document.getElementById('edit-student-modal').classList.add('hidden');
        showToast('Student updated successfully!');
        loadTeacherStudents();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('close-edit-sheet-stu-modal').onclick = () => {
      document.getElementById('edit-sheet-student-modal').classList.add('hidden');
    };

    document.getElementById('edit-sheet-student-form').onsubmit = async (e) => {
      e.preventDefault();
      const origCode = document.getElementById('ess-orig-code').value;
      const scores = {};
      document.querySelectorAll('.ess-score-input').forEach((inp) => {
        scores[inp.dataset.subj] = parseFloat(inp.value || '0');
      });
      const body = {
        student_name: document.getElementById('ess-name').value.trim(),
        new_student_code: document.getElementById('ess-code').value.trim(),
        email: document.getElementById('ess-email').value.trim(),
        scores,
        attended_days: parseInt(document.getElementById('ess-att-days').value || '0', 10),
        total_days: Math.max(parseInt(document.getElementById('ess-tot-days').value || '1', 10), 1),
      };
      const pw = document.getElementById('ess-pass').value;
      if (pw) body.password = pw;
      try {
        await apiFetch(`/api/sheets/${currentSheetId}/students/${encodeURIComponent(origCode)}`, {
          method: 'PATCH',
          body: JSON.stringify(body),
        });
        document.getElementById('edit-sheet-student-modal').classList.add('hidden');
        showToast('Student marks & login updated!');
        await loadTeacherStudents();
        await loadAnalytics(currentSheetId);
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('sheet-selector').onchange = (e) => {
      if (e.target.value) loadAnalytics(e.target.value);
    };

    const delSheetBtn = document.getElementById('delete-sheet-btn');
    if (delSheetBtn) {
      delSheetBtn.onclick = async () => {
        if (!currentSheetId) return showToast('No sheet selected.');
        try {
          await apiFetch(`/api/sheets/${currentSheetId}`, { method: 'DELETE' });
          currentSheetId = null;
          showToast('Grade sheet deleted.');
          await loadSheetsList();
          await loadAnalytics('latest');
        } catch (err) {
          showToast(err.message);
        }
      };
    }

    document.getElementById('load-sample-btn').onclick = async () => {
      const btn = document.getElementById('load-sample-btn');
      btn.disabled = true;
      btn.textContent = 'Loading...';
      try {
        const res = await apiFetch('/api/sample', { method: 'POST' });
        currentSheetId = res.sheet_id;
        showToast('Sample class data loaded and analyzed!');
        await loadTeacherStudents();
        await loadSheetsList();
        await loadAnalytics(currentSheetId);
        switchView('tview-overview');
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = '⚡ Load Sample Data';
      }
    };

    document.getElementById('upload-grade-form').onsubmit = async (e) => {
      e.preventDefault();
      const file = document.getElementById('grade-file').files[0];
      if (!file) return showToast('Please select a CSV or Excel file.');
      const btn = document.getElementById('upload-grade-btn');
      btn.disabled = true;
      btn.textContent = 'Uploading & Analyzing...';
      const fd = new FormData();
      fd.append('file', file);
      fd.append('exam_name', document.getElementById('exam-name').value);
      fd.append('semester', document.getElementById('semester-name').value);
      fd.append('pass_mark', document.getElementById('pass-mark').value);
      if (currentClassId) fd.append('class_id', String(currentClassId));
      try {
        const res = await apiFetch('/api/upload', { method: 'POST', body: fd });
        currentSheetId = res.sheet_id;
        showToast(`Grade sheet "${file.name}" uploaded & analyzed!`);
        await loadTeacherStudents();
        await loadSheetsList();
        await loadAnalytics(currentSheetId);
        switchView('tview-overview');
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = 'Upload & Analyze Marks';
      }
    };

    document.getElementById('upload-att-form').onsubmit = async (e) => {
      e.preventDefault();
      const file = document.getElementById('att-file').files[0];
      if (!file) return showToast('Please select an attendance file.');
      const btn = document.getElementById('upload-att-btn');
      btn.disabled = true;
      btn.textContent = 'Uploading...';
      const fd = new FormData();
      fd.append('file', file);
      if (currentClassId) fd.append('class_id', String(currentClassId));
      try {
        const res = await apiFetch('/api/attendance/upload', { method: 'POST', body: fd });
        showToast(`Attendance uploaded (${res.low_attendance_count} low-attendance alerts).`);
        await loadAnalytics(currentSheetId || 'latest');
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = 'Upload Attendance';
      }
    };

    document.getElementById('add-student-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await apiFetch('/api/teacher/students', {
          method: 'POST',
          body: JSON.stringify({
            full_name: document.getElementById('stu-name').value,
            student_code: document.getElementById('stu-code').value,
            email: document.getElementById('stu-email').value,
            password: document.getElementById('stu-pass').value || 'Student@123',
            class_id: currentClassId,
          }),
        });
        showToast('Student account added!');
        e.target.reset();
        loadTeacherStudents();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('bulk-student-form').onsubmit = async (e) => {
      e.preventDefault();
      const file = document.getElementById('bulk-student-file').files[0];
      if (!file) return showToast('Please select a student roster file.');
      const fd = new FormData();
      fd.append('file', file);
      if (currentClassId) fd.append('class_id', String(currentClassId));
      try {
        const res = await apiFetch('/api/teacher/students/bulk', { method: 'POST', body: fd });
        showToast(`Imported ${res.added_count} students (${res.duplicate_count} duplicates skipped).`);
        loadTeacherStudents();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('export-pdf-btn').onclick = () => {
      if (!currentSheetId) return showToast('Upload or load a grade sheet first.');
      window.open(`/api/reports/${currentSheetId}/pdf?token=${encodeURIComponent(getToken())}`, '_blank');
    };
    document.getElementById('export-excel-btn').onclick = () => {
      if (!currentSheetId) return showToast('Upload or load a grade sheet first.');
      window.open(`/api/reports/${currentSheetId}/excel?token=${encodeURIComponent(getToken())}`, '_blank');
    };
  });
})();
