/**
 * Admin Control Center Logic: Permissions, Users, Parent Links, Classes, Audit Logs & User Chat Viewer
 */

(function () {
  const PERM_LABELS = [
    ['can_upload_sheets', 'Upload Grade Sheets'],
    ['can_view_all_students', 'View All Individual Students'],
    ['can_use_text_chat', 'Use AI Text Chatbot'],
    ['can_use_live_voice', 'Use Gemini Live Voice'],
    ['can_view_subject_gaps', 'View Subject Gaps'],
    ['can_view_leaderboard', 'View Leaderboard'],
    ['leaderboard_anonymized', 'Anonymize Leaderboard Names'],
  ];

  let permState = null;

  async function loadPermissions() {
    permState = await apiFetch('/api/admin/permissions');
    const body = document.getElementById('perms-body');
    body.innerHTML = PERM_LABELS.map(([key, label]) => {
      const cells = ['teacher', 'student', 'parent']
        .map(
          (role) =>
            `<td><input type="checkbox" class="perm-chk" data-role="${role}" data-key="${key}" ${permState[role][key] ? 'checked' : ''} /></td>`
        )
        .join('');
      return `<tr><td><strong>${label}</strong></td>${cells}</tr>`;
    }).join('');
  }

  async function loadUsersAndLinks() {
    const data = await apiFetch('/api/admin/users');
    const users = data.users || [];
    const links = data.parent_links || [];

    const body = document.getElementById('users-body');
    body.innerHTML = users
      .map(
        (u) => `
      <tr>
        <td><strong>${u.full_name}</strong></td>
        <td class="mono" style="font-size:0.8rem;">${u.email}</td>
        <td class="mono" style="font-size:0.8rem;">${u.password_plain || '••••••'}</td>
        <td><span class="badge badge-info">${u.role}</span></td>
        <td class="mono">${u.student_code || '--'}</td>
        <td><span class="badge ${u.is_active ? 'badge-pass' : 'badge-fail'}">${u.is_active ? 'Active' : 'Suspended'}</span></td>
        <td>
          <div style="display:flex;gap:0.35rem;align-items:center;">
            <button class="btn btn-sm edit-user-btn" data-id="${u.id}" data-name="${u.full_name}" data-email="${u.email}" data-pw="${u.password_plain || ''}" data-role="${u.role}" data-code="${u.student_code || ''}" data-active="${u.is_active}">Edit</button>
            ${u.role !== 'admin' ? `<button class="btn btn-sm toggle-active-btn" data-id="${u.id}" data-active="${u.is_active}">${u.is_active ? 'Suspend' : 'Activate'}</button>` : ''}
            ${u.role !== 'admin' ? `<button class="btn btn-danger btn-sm del-user-btn" data-id="${u.id}">Delete</button>` : ''}
          </div>
        </td>
      </tr>`
      )
      .join('');

    body.querySelectorAll('.edit-user-btn').forEach((btn) => {
      btn.onclick = () => {
        document.getElementById('eu-id').value = btn.dataset.id;
        document.getElementById('eu-name').value = btn.dataset.name;
        document.getElementById('eu-email').value = btn.dataset.email;
        document.getElementById('eu-role').value = btn.dataset.role;
        document.getElementById('eu-code').value = btn.dataset.code;
        document.getElementById('eu-pass').value = btn.dataset.pw || '';
        document.getElementById('eu-active').value = btn.dataset.active;
        document.getElementById('edit-user-modal').classList.remove('hidden');
      };
    });

    body.querySelectorAll('.toggle-active-btn').forEach((btn) => {
      btn.onclick = async () => {
        const nextActive = btn.dataset.active !== 'true';
        await apiFetch(`/api/admin/users/${btn.dataset.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ is_active: nextActive }),
        });
        showToast('User status updated.');
        loadUsersAndLinks();
      };
    });

    body.querySelectorAll('.del-user-btn').forEach((btn) => {
      btn.onclick = async () => {
        await apiFetch(`/api/admin/users/${btn.dataset.id}`, { method: 'DELETE' });
        showToast('User deleted.');
        loadUsersAndLinks();
      };
    });

    const searchInp = document.getElementById('admin-user-search');
    if (searchInp) {
      searchInp.oninput = () => {
        const q = searchInp.value.trim().toLowerCase();
        body.querySelectorAll('tr').forEach((tr) => {
          tr.style.display = tr.textContent.toLowerCase().includes(q) ? '' : 'none';
        });
      };
    }

    // Populate Parent & Student dropdowns
    const parents = users.filter((u) => u.role === 'parent');
    const students = users.filter((u) => u.role === 'student');
    document.getElementById('link-parent-sel').innerHTML =
      parents.map((p) => `<option value="${p.id}">${p.full_name} (${p.email})</option>`).join('') || '<option value="">No parents</option>';
    document.getElementById('link-student-sel').innerHTML =
      students.map((s) => `<option value="${s.id}">${s.full_name} (${s.student_code || s.email})</option>`).join('') || '<option value="">No students</option>';

    document.getElementById('links-list').innerHTML = links
      .map(
        (l) => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:0.35rem 0;border-bottom:1px solid var(--border-hairline);">
        <span><strong>${l.parent_name}</strong> → ${l.student_name} (${l.student_code || ''})</span>
        <button class="btn btn-danger btn-sm unlink-btn" data-id="${l.id}">Unlink</button>
      </div>`
      )
      .join('') || '<div style="color:var(--text-muted);">No parent-student links yet.</div>';

    document.querySelectorAll('.unlink-btn').forEach((btn) => {
      btn.onclick = async () => {
        await apiFetch(`/api/admin/parent-links/${btn.dataset.id}`, { method: 'DELETE' });
        showToast('Link removed.');
        loadUsersAndLinks();
      };
    });

    // Populate Chat Audit user list
    document.getElementById('chat-users-body').innerHTML = users
      .map(
        (u) => `
      <tr>
        <td><strong>${u.full_name}</strong><div style="font-size:0.75rem;color:var(--text-muted);">${u.email}</div></td>
        <td><span class="badge badge-info">${u.role}</span></td>
        <td><button class="btn btn-sm view-chat-btn" data-id="${u.id}">View Chats</button></td>
      </tr>`
      )
      .join('');

    document.querySelectorAll('.view-chat-btn').forEach((btn) => {
      btn.onclick = () => loadUserChats(btn.dataset.id);
    });
  }

  async function loadUserChats(userId) {
    const data = await apiFetch(`/api/admin/chats/${userId}`);
    document.getElementById('chat-audit-title').textContent = `Chats: ${data.user.full_name} (${data.user.role})`;
    const box = document.getElementById('chat-audit-messages');
    if (!data.messages.length) {
      box.innerHTML = '<div style="color:var(--text-muted);font-size:0.86rem;">No chat or voice messages recorded for this user.</div>';
      return;
    }
    box.innerHTML = data.messages
      .map(
        (m) => `
      <div class="chat-bubble ${m.sender}" style="max-width:95%;">
        <div style="font-size:0.7rem;opacity:0.8;margin-bottom:0.2rem;">${m.sender.toUpperCase()} • ${m.mode.toUpperCase()} • ${m.language} • ${m.created_at}</div>
        <div>${m.message}</div>
      </div>`
      )
      .join('');
  }

  async function loadClassesAndAudit() {
    const clsData = await apiFetch('/api/admin/classes');
    document.getElementById('classes-list').innerHTML = (clsData.classes || [])
      .map(
        (c) => `
      <div style="display:flex;justify-content:space-between;align-items:center;padding:0.5rem 0;border-bottom:1px solid var(--border-hairline);font-size:0.82rem;gap:0.5rem;flex-wrap:wrap;">
        <div>
          <span class="badge badge-info mono">${c.classroom_code || '001'}</span>
          <strong>${c.name}</strong> • ${c.degree || 'B.E.'} (${c.semester})
          <div style="font-size:0.74rem;color:var(--text-muted);">${c.department_name || ''} • ${c.student_count ?? 0} students • ${c.exam_count ?? 0} exams</div>
        </div>
        <div style="display:flex;gap:0.35rem;">
          <button class="btn btn-sm inspect-cls-btn" data-id="${c.id}">Inspect</button>
          <button class="btn btn-danger btn-sm del-cls-btn" data-id="${c.id}">Delete</button>
        </div>
      </div>`
      )
      .join('');

    document.querySelectorAll('.inspect-cls-btn').forEach((btn) => {
      btn.onclick = async () => {
        const ov = await apiFetch(`/api/admin/classes/${btn.dataset.id}/overview`);
        const box = document.getElementById('admin-class-inspector');
        box.classList.remove('hidden');
        const stuHtml = (ov.students || [])
          .map((s) => `<span class="badge badge-info" style="margin:0.15rem;">${s.student_code || ''} ${s.full_name}</span>`)
          .join('') || '<span style="color:var(--text-muted);">No students in this classroom</span>';
        const exHtml = (ov.exams || [])
          .map((e) => `<span class="badge badge-pass" style="margin:0.15rem;">${e.exam_name} (${e.semester})</span>`)
          .join('') || '<span style="color:var(--text-muted);">No exams uploaded</span>';
        box.innerHTML = `
          <div style="font-weight:700;margin-bottom:0.4rem;">Classroom ${ov.classroom.classroom_code}: ${ov.classroom.name} (${ov.classroom.degree} • ${ov.classroom.semester})</div>
          <div style="font-size:0.78rem;margin-bottom:0.35rem;"><strong>Students (${ov.students.length}):</strong> ${stuHtml}</div>
          <div style="font-size:0.78rem;"><strong>Exams (${ov.exams.length}):</strong> ${exHtml}</div>
        `;
      };
    });

    document.querySelectorAll('.del-cls-btn').forEach((btn) => {
      btn.onclick = async () => {
        await apiFetch(`/api/admin/classes/${btn.dataset.id}`, { method: 'DELETE' });
        showToast('Classroom deleted.');
        loadClassesAndAudit();
      };
    });

    const auditData = await apiFetch('/api/admin/audit-logs');
    document.getElementById('audit-body').innerHTML = (auditData.logs || [])
      .map(
        (l) => `
      <tr>
        <td class="mono" style="font-size:0.74rem;">${l.created_at}</td>
        <td>${l.actor_name || 'System'} <span class="badge badge-info">${l.actor_role || ''}</span></td>
        <td class="mono" style="font-size:0.78rem;">${l.action}</td>
        <td class="mono" style="font-size:0.78rem;">${l.target_type}:${l.target_id}</td>
      </tr>`
      )
      .join('');
  }

  document.addEventListener('DOMContentLoaded', async () => {
    const user = await requireAuth(['admin']);
    if (!user) return;
    if (window.SmartMarksAssistant) window.SmartMarksAssistant.init();

    const auRoleSel = document.getElementById('au-role');
    const auCodeWrap = document.getElementById('au-code-wrap');
    if (auRoleSel && auCodeWrap) {
      const syncCodeVis = () => auCodeWrap.classList.toggle('hidden', auRoleSel.value !== 'student');
      auRoleSel.onchange = syncCodeVis;
      syncCodeVis();
    }

    document.querySelectorAll('.tab-btn[data-tab]').forEach((btn) => {
      btn.onclick = () => {
        document.querySelectorAll('.tab-btn[data-tab]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        document.querySelectorAll('.admin-tab').forEach((sec) => sec.classList.add('hidden'));
        document.getElementById(btn.dataset.tab).classList.remove('hidden');
      };
    });

    await Promise.all([loadPermissions(), loadUsersAndLinks(), loadClassesAndAudit()]);

    document.getElementById('close-edit-user-modal').onclick = () => {
      document.getElementById('edit-user-modal').classList.add('hidden');
    };

    document.getElementById('edit-user-form').onsubmit = async (e) => {
      e.preventDefault();
      const id = document.getElementById('eu-id').value;
      const body = {
        full_name: document.getElementById('eu-name').value.trim(),
        email: document.getElementById('eu-email').value.trim(),
        role: document.getElementById('eu-role').value,
        student_code: document.getElementById('eu-code').value.trim() || null,
        is_active: document.getElementById('eu-active').value === 'true',
      };
      const pw = document.getElementById('eu-pass').value;
      if (pw) body.password = pw;
      try {
        await apiFetch(`/api/admin/users/${id}`, { method: 'PATCH', body: JSON.stringify(body) });
        document.getElementById('edit-user-modal').classList.add('hidden');
        showToast('User updated successfully!');
        loadUsersAndLinks();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('save-perms-btn').onclick = async () => {
      document.querySelectorAll('.perm-chk').forEach((chk) => {
        permState[chk.dataset.role][chk.dataset.key] = chk.checked;
      });
      await apiFetch('/api/admin/permissions', { method: 'PUT', body: JSON.stringify(permState) });
      showToast('Permissions saved and enforced!');
    };

    document.getElementById('admin-create-user-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await apiFetch('/api/admin/users', {
          method: 'POST',
          body: JSON.stringify({
            full_name: document.getElementById('au-name').value,
            email: document.getElementById('au-email').value,
            role: document.getElementById('au-role').value,
            student_code: document.getElementById('au-code').value || null,
            password: document.getElementById('au-pass').value,
          }),
        });
        showToast('User created!');
        e.target.reset();
        loadUsersAndLinks();
      } catch (err) {
        showToast(err.message);
      }
    };

    document.getElementById('link-parent-form').onsubmit = async (e) => {
      e.preventDefault();
      const parent_id = parseInt(document.getElementById('link-parent-sel').value, 10);
      const student_id = parseInt(document.getElementById('link-student-sel').value, 10);
      if (!parent_id || !student_id) return showToast('Select both a parent and a student.');
      await apiFetch('/api/admin/parent-links', {
        method: 'POST',
        body: JSON.stringify({ parent_id, student_id }),
      });
      showToast('Parent linked to student!');
      loadUsersAndLinks();
    };

    document.getElementById('create-class-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await apiFetch('/api/admin/classes', {
          method: 'POST',
          body: JSON.stringify({
            classroom_code: document.getElementById('cc-room').value.trim(),
            degree: document.getElementById('cc-degree').value,
            department_name: document.getElementById('cc-dept').value,
            department_code: document.getElementById('cc-code').value,
            class_name: document.getElementById('cc-name').value,
            semester: document.getElementById('cc-sem').value,
          }),
        });
        showToast('Classroom added!');
        e.target.reset();
        loadClassesAndAudit();
      } catch (err) {
        showToast(err.message);
      }
    };
  });
})();
