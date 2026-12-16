(() => {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => [...document.querySelectorAll(selector)];
  let currentUser = null;
  let tasks = [];
  let users = [];
  let departments = [];
  let notifications = [];
  let activeFilter = "all";

  const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));
  const initials = (name) => String(name || "U").trim().split(/\s+/).slice(0, 2).map(part => part[0]).join("").replace(/[^a-z0-9]/gi, "").toUpperCase() || "U";
  const formatDate = (value) => value ? new Date(value).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "—";
  const statusClass = (value) => `status-${String(value).toLowerCase().replace(/\s+/g, "-")}`;
  const localToday = () => {
    const today = new Date();
    return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  };
  const isTaskOverdue = (task) => !["Completed", "Approved"].includes(task.status) && String(task.deadline).slice(0, 10) < localToday();
  const displayStatus = (task) => isTaskOverdue(task) ? "Overdue" : task.status;
  const priorityHTML = (value) => `<span class="priority priority-${escapeHTML(String(value).toLowerCase())}">${escapeHTML(value)}</span>`;
  const priorityRank = (value) => ({ Critical: 0, High: 1, Medium: 2, Low: 3 }[value] ?? 4);
  const isTaskCompleted = (task) => task.status === "Completed";
  // Sort active work by priority, then overdue status and nearest deadline.
  const priorityOrder = (a, b) => {
    if (isTaskCompleted(a) !== isTaskCompleted(b)) return isTaskCompleted(a) ? 1 : -1;
    const priorityDifference = priorityRank(a.priority) - priorityRank(b.priority);
    if (priorityDifference) return priorityDifference;
    const overdueDifference = Number(isTaskOverdue(b)) - Number(isTaskOverdue(a));
    if (overdueDifference) return overdueDifference;
    const deadlineDifference = new Date(a.deadline) - new Date(b.deadline);
    if (!Number.isNaN(deadlineDifference) && deadlineDifference) return deadlineDifference;
    return new Date(b.created_at) - new Date(a.created_at);
  };
  const statusHTML = (value) => `<span class="status ${statusClass(value)}">${escapeHTML(value)}</span>`;

  async function api(url, options = {}) {
    const settings = { ...options, headers: { ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }), ...(options.headers || {}) } };
    const response = await fetch(url, settings);
    const contentType = response.headers.get("content-type") || "";
    const result = contentType.includes("application/json") ? await response.json() : null;
    if (!response.ok) throw new Error(result?.error || "The request could not be completed.");
    return result;
  }

  function toast(message) {
    const element = $("#toast");
    if (!element) return;
    element.textContent = message;
    element.classList.add("show");
    window.setTimeout(() => element.classList.remove("show"), 2600);
  }

  function openModal(id) { $(id)?.classList.add("open"); }
  function closeModal(id) { $(id)?.classList.remove("open"); }
  function openPage(name) {
    const page = $(`#page-${name}`);
    if (!page) return;
    $$(".page").forEach(item => item.classList.toggle("active", item === page));
    $$(".nav-item[data-page]").forEach(item => item.classList.toggle("active", item.dataset.page === name));
    const labels = { dashboard: "Overview", tasks: "Tasks", workflow: "Workflow", analytics: "Analytics", notifications: "Notifications", reports: "Reports", users: "Users & Departments", settings: "Settings" };
    $("#breadcrumbPage").textContent = labels[name] || name;
    $("#sidebar").classList.remove("mobile-open");
    if (name === "tasks") renderTasks();
    if (name === "workflow") renderWorkflow();
    if (name === "analytics") loadAnalytics();
    if (name === "notifications") renderNotifications();
    if (name === "users") renderUsers();
    if (name === "reports") loadActivity();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function visibleTasks() { return tasks; }

  function taskRow(task) {
    return `<tr>
      <td><div class="task-title"><b>${escapeHTML(task.title)}</b><small>${escapeHTML(task.department_name)} · #KS-${task.task_id}</small></div></td>
      <td><div class="person"><span class="mini-avatar">${initials(task.assignee_name)}</span>${escapeHTML(task.assignee_name)}</div></td>
      <td>${priorityHTML(task.priority)}</td><td>${formatDate(task.deadline)}</td><td>${statusHTML(displayStatus(task))}</td>
      <td><button class="row-action" data-detail="${task.task_id}" title="Open task details">View</button></td>
    </tr>`;
  }

  function renderTasks() {
    const search = (( $("#taskSearch")?.value || $("#globalSearch")?.value) || "").toLowerCase().trim();
    const status = $("#statusFilter")?.value || "";
    const priority = $("#priorityFilter")?.value || "";
    const list = visibleTasks().filter(task => {
      const text = `${task.title} ${task.assignee_name} ${task.department_name}`.toLowerCase();
      const overdue = isTaskOverdue(task);
      const statusMatches = !status || (status === "Overdue" ? overdue : task.status === status);
      return (!search || text.includes(search)) && statusMatches && (!priority || task.priority === priority);
    }).sort(priorityOrder);
    $("#tasksTableBody").innerHTML = list.length ? list.map(taskRow).join("") : '<tr><td colspan="6" class="empty-state">No tasks found.</td></tr>';
    $("#taskCountText").textContent = `Showing ${list.length} of ${tasks.length} tasks`;
    $("#taskTotal").textContent = tasks.length;
    $("#taskPending").textContent = tasks.filter(t => ["Assigned", "Returned"].includes(t.status)).length;
    $("#taskProgress").textContent = tasks.filter(t => ["In Progress", "Submitted", "Under Review", "Approved"].includes(t.status)).length;
    $("#taskCompleted").textContent = tasks.filter(t => t.status === "Completed").length;
    const openTasks = tasks.filter(t => !isTaskCompleted(t) && t.status !== "Approved");
    ["Critical", "High", "Medium", "Low"].forEach(level => {
      const counter = $(`#priority${level}`);
      if (counter) counter.textContent = openTasks.filter(t => t.priority === level).length;
    });
  }

  function renderDashboard() {
    const completed = tasks.filter(t => t.status === "Completed").length;
    const pending = tasks.filter(t => ["Assigned", "Returned"].includes(t.status)).length;
    const overdue = tasks.filter(isTaskOverdue).length;
    const inProgress = tasks.filter(t => ["In Progress", "Submitted", "Under Review", "Approved"].includes(t.status)).length;
    $("#statTotal").textContent = tasks.length;
    $("#statPending").textContent = pending;
    $("#statCompleted").textContent = completed;
    $("#statOverdue").textContent = overdue;
    $("#recentHeading").textContent = currentUser.role === "Employee" ? "My Priority Action List" : currentUser.role === "Reviewer" ? "Priority Review List" : "Priority Action List";
    const recent = [...tasks].sort(priorityOrder).slice(0, 5);
    $("#recentTasksBody").innerHTML = recent.length ? recent.map(taskRow).join("") : '<tr><td colspan="6" class="empty-state">No tasks have been assigned yet.</td></tr>';
    const upcoming = [...tasks].filter(t => !["Completed", "Approved"].includes(t.status)).sort((a, b) => new Date(a.deadline) - new Date(b.deadline)).slice(0, 5);
    $("#deadlineList").innerHTML = upcoming.length ? upcoming.map(task => {
      const d = new Date(task.deadline);
      return `<div class="deadline-item"><div class="date-tile"><small>${d.toLocaleDateString("en-IN", { month: "short" }).toUpperCase()}</small><b>${d.getDate()}</b></div><div class="deadline-copy"><b>${escapeHTML(task.title)}</b><small>${escapeHTML(task.assignee_name)} · ${escapeHTML(task.priority)} priority</small></div></div>`;
    }).join("") : '<p class="muted">No upcoming deadlines.</p>';
    const workload = {};
    tasks.filter(t => !["Completed", "Approved"].includes(t.status)).forEach(t => workload[t.assignee_name] = (workload[t.assignee_name] || 0) + 1);
    const people = Object.entries(workload).slice(0, 5);
    const max = Math.max(1, ...people.map(p => p[1]));
    $("#workloadContent").innerHTML = people.length ? people.map(([name, count]) => `<div class="workload-row"><span>${escapeHTML(name.split(" ")[0])}</span><div class="track"><div class="fill" style="width:${count / max * 100}%"></div></div><b>${count}</b></div>`).join("") : '<p class="muted">No open assignments.</p>';
    const rate = tasks.length ? Math.round(completed * 100 / tasks.length) : 0;
    const completedEnd = tasks.length ? completed * 100 / tasks.length : 0;
    const progressEnd = tasks.length ? (completed + inProgress) * 100 / tasks.length : 0;
    $("#donut").style.background = `conic-gradient(#3977e8 0 ${completedEnd}%,#20a477 ${completedEnd}% ${progressEnd}%,#f2a93b ${progressEnd}% 100%)`;
    $("#completionRate").textContent = `${rate}%`;
    $("#chartLegend").innerHTML = `<div><i class="legend-dot" style="background:#3977e8"></i>Completed <b>${completed}</b></div><div><i class="legend-dot" style="background:#20a477"></i>In progress <b>${inProgress}</b></div><div><i class="legend-dot" style="background:#f2a93b"></i>Pending <b>${pending}</b></div>`;
    const unread = notifications.filter(n => !n.is_read).length;
    $("#unreadBadge").textContent = unread;
    $("#unreadBadge").classList.toggle("role-hidden", unread === 0);
  }

  function renderWorkflow() {
    const columns = [
      ["Assigned / Returned", ["Assigned", "Returned"]],
      ["In Progress", ["In Progress"]],
      ["For Review", ["Submitted", "Under Review"]],
      ["Completed", ["Approved", "Completed"]]
    ];
    $("#kanbanBoard").innerHTML = columns.map(([title, statuses]) => {
      const items = tasks.filter(task => statuses.includes(task.status));
      return `<section class="kanban-col"><div class="kanban-head">${title}<span class="kanban-count">${items.length}</span></div>${items.map(task => `<article class="kanban-card"><b>${escapeHTML(task.title)}</b><small>${escapeHTML(task.assignee_name)} · Due ${formatDate(task.deadline)}</small><div class="kanban-bottom"><span class="mini-avatar">${initials(task.assignee_name)}</span>${priorityHTML(task.priority)}<button class="row-action" data-detail="${task.task_id}">View</button></div></article>`).join("") || '<p class="muted">No tasks in this stage.</p>'}</section>`;
    }).join("");
  }

  const chartPalette = ["#3977e8", "#20a477", "#f2a93b", "#8967d8", "#e56b78", "#39a7bd", "#e18b45"];

  function renderAnalyticsChart(canvasId, values, type = "bar") {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const parent = canvas.parentElement;
    parent.querySelector(".chart-empty")?.remove();
    parent.querySelector(".chart-legend-inline")?.remove();
    const entries = Object.entries(values || {}).filter(([, count]) => Number(count) > 0);
    if (!entries.length) {
      canvas.hidden = true;
      const empty = document.createElement("p");
      empty.className = "muted chart-empty";
      empty.textContent = "No records available yet. Charts will appear when tasks are added.";
      parent.appendChild(empty);
      return;
    }

    canvas.hidden = false;
    const width = Math.max(canvas.clientWidth || 320, 260);
    const height = Math.max(canvas.clientHeight || 240, 200);
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    context.font = "12px Segoe UI, Arial, sans-serif";
    context.lineCap = "round";

    if (type === "pie" || type === "doughnut") {
      const total = entries.reduce((sum, [, value]) => sum + Number(value), 0);
      const radius = Math.min(height * 0.42, width * 0.29, 105);
      const cx = width / 2;
      const cy = height / 2;
      let angle = -Math.PI / 2;
      entries.forEach(([name, value], index) => {
        const slice = Number(value) / total * Math.PI * 2;
        context.beginPath();
        context.moveTo(cx, cy);
        context.arc(cx, cy, radius, angle, angle + slice);
        context.closePath();
        context.fillStyle = chartPalette[index % chartPalette.length];
        context.fill();
        if (slice > 0.32) {
          const mid = angle + slice / 2;
          const labelRadius = radius * 0.68;
          context.fillStyle = "#ffffff";
          context.font = "700 11px Segoe UI, Arial, sans-serif";
          context.textAlign = "center";
          context.textBaseline = "middle";
          context.fillText(`${Math.round(Number(value) / total * 100)}%`, cx + Math.cos(mid) * labelRadius, cy + Math.sin(mid) * labelRadius);
        }
        angle += slice;
      });
      if (type === "doughnut") {
        context.beginPath();
        context.arc(cx, cy, radius * 0.57, 0, Math.PI * 2);
        context.fillStyle = "#ffffff";
        context.fill();
        context.textAlign = "center";
        context.textBaseline = "middle";
        context.fillStyle = "#25384d";
        context.font = "700 22px Segoe UI, Arial, sans-serif";
        context.fillText(String(total), cx, cy - 5);
        context.fillStyle = "#8995a4";
        context.font = "10px Segoe UI, Arial, sans-serif";
        context.fillText("TOTAL TASKS", cx, cy + 15);
      }
      const legend = document.createElement("div");
      legend.className = "chart-legend-inline";
      legend.innerHTML = entries.map(([name, value], index) => `<span><i style="background:${chartPalette[index % chartPalette.length]}"></i>${escapeHTML(name)} <b>${Number(value)}</b></span>`).join("");
      parent.appendChild(legend);
      return;
    }

    const left = Math.min(132, Math.max(82, width * 0.32));
    const right = 32;
    const top = 13;
    const bottom = height - 34;
    const max = Math.max(1, ...entries.map(([, value]) => Number(value)));
    const rowHeight = (bottom - top) / entries.length;
    entries.forEach(([name, value], index) => {
      const y = top + index * rowHeight;
      const barWidth = Math.max(3, (width - left - right) * Number(value) / max);
      context.textAlign = "right";
      context.textBaseline = "middle";
      context.fillStyle = "#586a7e";
      context.font = "11px Segoe UI, Arial, sans-serif";
      context.fillText(String(name).length > 19 ? `${String(name).slice(0, 17)}…` : String(name), left - 10, y + rowHeight / 2);
      context.fillStyle = "#edf1f7";
      context.beginPath();
      context.roundRect(left, y + rowHeight * 0.23, width - left - right, Math.min(25, rowHeight * 0.54), 8);
      context.fill();
      const gradient = context.createLinearGradient(left, 0, left + barWidth, 0);
      gradient.addColorStop(0, chartPalette[index % chartPalette.length]);
      gradient.addColorStop(1, "#8ab4ff");
      context.fillStyle = gradient;
      context.beginPath();
      context.roundRect(left, y + rowHeight * 0.23, barWidth, Math.min(25, rowHeight * 0.54), 8);
      context.fill();
      context.textAlign = "left";
      context.fillStyle = "#40536a";
      context.font = "700 11px Segoe UI, Arial, sans-serif";
      context.fillText(String(value), Math.min(width - 22, left + barWidth + 8), y + rowHeight / 2);
    });
  }

  async function loadAnalytics() {
    try {
      const data = await api('/api/analytics');
      $("#analyticsCompletion").textContent = `${data.completion_rate}%`;
      $("#analyticsOpen").textContent = data.pending;
      $("#analyticsOverdue").textContent = data.overdue;
      $("#analyticsPeople").textContent = data.people;
      renderAnalyticsChart("statusChart", data.by_status, "pie");
      renderAnalyticsChart("assigneeChart", data.by_person, "bar");
      renderAnalyticsChart("priorityChart", data.by_priority, "doughnut");
      $("#focusInsight").textContent = data.overdue ? `${data.overdue} task(s) are past their deadline. Review these first, then follow up on items waiting for approval.` : "No overdue tasks at present. Keep reviewing upcoming deadlines and tasks waiting for approval.";
    } catch (error) { toast(error.message); }
  }

  function renderNotifications() {
    const list = notifications.filter(n => activeFilter === "all" || !n.is_read);
    $("#notificationList").innerHTML = list.length ? list.map(n => `<article class="notification ${n.is_read ? "" : "unread"}"><div class="notif-icon">${n.notification_type === "workflow" ? "✓" : "▤"}</div><div class="notif-copy"><b>${escapeHTML(n.title)}</b><p>${escapeHTML(n.message)}</p><small>${new Date(n.created_at).toLocaleString("en-IN")}</small></div>${n.is_read ? "" : `<button class="text-btn" data-read="${n.notification_id}">Mark read</button>`}</article>`).join("") : '<p class="empty-state">No notifications to show.</p>';
    const unread = notifications.filter(n => !n.is_read).length;
    $("#unreadCount").textContent = unread;
    $$("[data-notif-filter]").forEach(button => button.classList.toggle("active", button.dataset.notifFilter === activeFilter));
  }

  function renderUsers() {
    const search = ($("#userSearch")?.value || "").toLowerCase();
    const list = users.filter(user => `${user.full_name} ${user.department_name} ${user.role_name} ${user.email}`.toLowerCase().includes(search));
    $("#usersTableBody").innerHTML = list.length ? list.map(user => `<tr><td><div class="person"><span class="mini-avatar">${initials(user.full_name)}</span><div class="task-title"><b>${escapeHTML(user.full_name)}</b><small>${escapeHTML(user.email)}</small></div></div></td><td>${escapeHTML(user.department_name)}</td><td><span class="role-pill role-${escapeHTML(user.role_name.toLowerCase())}">${escapeHTML(user.role_name)}</span></td><td><span class="status ${user.is_active ? "status-completed" : "status-overdue"}">${user.is_active ? "Active" : "Pending approval / inactive"}</span>${currentUser.role === "Admin" ? `<button class="text-btn" data-toggle-user="${user.user_id}" data-active="${user.is_active ? 0 : 1}">${user.is_active ? "Deactivate" : "Activate"}</button>` : ""}</td></tr>`).join("") : '<tr><td colspan="4" class="empty-state">No users found.</td></tr>';
    $("#userTotal").textContent = users.length;
    $("#userActive").textContent = users.filter(user => user.is_active).length;
  }

  async function loadAll() {
    try {
      // Load the signed-in user first so a secondary API failure cannot leave
      // currentUser null and break role/department dropdown initialization.
      currentUser = await api('/api/me');
      const [taskResult, notificationResult] = await Promise.allSettled([
        api('/api/tasks'),
        api('/api/notifications')
      ]);
      tasks = taskResult.status === "fulfilled" ? taskResult.value : [];
      notifications = notificationResult.status === "fulfilled" ? notificationResult.value : [];
      if (taskResult.status === "rejected") console.error("Tasks could not be loaded:", taskResult.reason);
      if (notificationResult.status === "rejected") console.error("Notifications could not be loaded:", notificationResult.reason);
      const me = currentUser;
      $("#profileName").textContent = me.name;
      $("#profileRole").textContent = me.role || "Role not assigned";
      $("#profileAvatar").textContent = initials(me.name);
      $("#settingsName").value = me.name;
      $("#settingsRole").value = me.role;
      $("#welcomeTitle").textContent = `Welcome, ${me.name.split(" ")[0]}.`;
      $("#welcomeSubtitle").textContent = ({ Admin: "Manage users, departments and work across the workspace.", Officer: "Here’s what’s happening across your department today.", Employee: "Here are your assigned tasks and next steps.", Reviewer: "Review submitted work and help tasks move towards completion." })[me.role];
      $("#todayLabel").textContent = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }).toUpperCase();
      const isAdmin = me.role === "Admin";
      const canCreate = ["Admin", "Officer"].includes(me.role);
      $$(".admin-only").forEach(element => element.classList.toggle("role-hidden", !isAdmin));
      ["#dashboardCreateBtn", "#tasksCreateBtn"].forEach(selector => $(selector).classList.toggle("role-hidden", !canCreate));
      $("#addUserBtn").classList.toggle("role-hidden", !isAdmin);
      if (["Admin", "Officer"].includes(me.role)) {
        users = await api('/api/users');
        $("#page-users").classList.toggle("role-hidden", !isAdmin);
      }
      renderDashboard(); renderTasks(); renderWorkflow(); renderNotifications();
      if (isAdmin || me.role === "Officer") renderUsers();
      $("#addDepartmentBtn").classList.toggle("role-hidden", !isAdmin);
      $("#activityPanel").classList.toggle("role-hidden", !["Admin", "Officer"].includes(me.role));
    } catch (error) {
      toast(error.message);
      if (error.message.toLowerCase().includes("sign in")) window.location.href = "/login";
    }
  }

  async function loadFormOptions() {
    if (!currentUser || !["Admin", "Officer"].includes(currentUser.role)) return;
    departments = await api('/api/departments');
    $("#departmentTotal").textContent = departments.length;
    const departmentOptions = departments.map(d => `<option value="${d.department_id}">${escapeHTML(d.department_name)}</option>`).join("");
    const departmentPlaceholder = departments.length
      ? `<option value="">Select department</option>${departmentOptions}`
      : '<option value="">No active departments found — ask Admin to add one</option>';
    $("#taskDepartmentInput").innerHTML = departmentPlaceholder;
    $("#newUserDepartment").innerHTML = departmentPlaceholder;
    $("#taskDepartmentInput").onchange = updateAssignees;
    if (currentUser.role === "Officer") {
      $("#taskDepartmentInput").value = currentUser.department_id;
      $("#taskDepartmentInput").disabled = true;
    }
    if (currentUser.role === "Admin") {
      const roles = await api('/api/roles');
      $("#newUserRole").innerHTML = roles.length
        ? `<option value="">Select role</option>${roles.map(role => `<option value="${role.role_id}">${escapeHTML(role.role_name)}</option>`).join("")}`
        : '<option value="">No roles found — run database setup</option>';
    }
    await updateAssignees();
  }

  async function updateAssignees() {
    const departmentId = $("#taskDepartmentInput").value;
    const list = await api('/api/users');
    const people = list.filter(person => person.is_active && Number(person.department_id || currentUser.department_id) === Number(departmentId));
    $("#taskAssigneeInput").innerHTML = people.map(person => `<option value="${person.user_id}">${escapeHTML(person.full_name)} (${escapeHTML(person.role_name)})</option>`).join("");
  }

  async function openTaskDetails(taskId) {
    const task = tasks.find(item => Number(item.task_id) === Number(taskId));
    if (!task) return;
    $("#detailTitle").textContent = task.title;
    $("#detailDescription").textContent = task.description || "No description provided.";
    $("#detailMeta").innerHTML = `<p><b>Department:</b> ${escapeHTML(task.department_name)} &nbsp; <b>Assigned to:</b> ${escapeHTML(task.assignee_name)}</p><p><b>Priority:</b> ${escapeHTML(task.priority)} &nbsp; <b>Deadline:</b> ${formatDate(task.deadline)} &nbsp; <b>Status:</b> ${escapeHTML(task.status)}</p>`;
    $("#uploadTaskId").value = taskId;
    const [history, documents] = await Promise.all([api(`/api/tasks/${taskId}/history`), api(`/api/tasks/${taskId}/documents`)]);
    $("#historyList").innerHTML = history.length ? history.map(item => `<div class="notification"><div class="notif-copy"><b>${escapeHTML(item.old_status || "Created")} → ${escapeHTML(item.new_status)}</b><p>${escapeHTML(item.remarks || "Status updated")}</p><small>${escapeHTML(item.changed_by_name)} · ${new Date(item.changed_at).toLocaleString("en-IN")}</small></div></div>`).join("") : '<p class="muted">No workflow updates.</p>';
    $("#documentList").innerHTML = documents.length ? documents.map(doc => `<p><a href="/documents/${doc.document_id}">${escapeHTML(doc.original_name)}</a> · ${escapeHTML(doc.uploaded_by)} · ${formatDate(doc.uploaded_at)}</p>`).join("") : '<p class="muted">No documents attached.</p>';
    $("#uploadForm").classList.toggle("role-hidden", currentUser.role === "Reviewer");
    let actions = "";
    if (currentUser.role === "Employee" && Number(task.assigned_to) === Number(currentUser.id)) {
      if (["Assigned", "Returned"].includes(task.status)) actions = `<button class="btn primary" data-next-status="In Progress" data-task-id="${taskId}">Start task</button>`;
      else if (task.status === "In Progress") actions = `<button class="btn primary" data-next-status="Submitted" data-task-id="${taskId}">Submit for review</button>`;
    } else if (currentUser.role === "Reviewer" && task.status === "Submitted") {
      actions = `<button class="btn primary" data-next-status="Under Review" data-task-id="${taskId}">Start review</button>`;
    } else if (currentUser.role === "Reviewer" && task.status === "Under Review") {
      actions = `<button class="btn primary" data-next-status="Approved" data-task-id="${taskId}">Approve</button> <button class="btn outline" data-next-status="Returned" data-task-id="${taskId}">Return for correction</button>`;
    } else if (["Admin", "Officer"].includes(currentUser.role) && task.status === "Approved") {
      actions = `<button class="btn primary" data-next-status="Completed" data-task-id="${taskId}">Mark completed</button>`;
    }
    if (actions) $("#detailMeta").insertAdjacentHTML("beforeend", `<div class="modal-foot">${actions}</div>`);
    openModal("#detailModal");
  }

  async function updateTaskStatus(task, nextStatus) {
    let remarks = "";
    if (nextStatus === "Returned") {
      const reason = prompt("Please enter the reason for returning this task:");
      if (reason === null) return;
      remarks = reason.trim() || "Returned for correction.";
    }
    try {
      await api(`/api/tasks/${task.task_id}/status`, { method: "PATCH", body: JSON.stringify({ status: nextStatus, remarks }) });
      await loadAll();
      toast(`Task moved to ${nextStatus}.`);
      // A task leaves the Reviewer's list after approval or return, so close its window.
      if (!tasks.some(item => Number(item.task_id) === Number(task.task_id))) closeModal("#detailModal");
      else if ($("#detailModal").classList.contains("open")) await openTaskDetails(task.task_id);
    } catch (error) { toast(error.message); }
  }

  // Navigation and mobile menu
  $$('[data-page]').forEach(button => button.addEventListener("click", () => openPage(button.dataset.page)));
  $("#mobileMenu").addEventListener("click", () => $("#sidebar").classList.toggle("mobile-open"));
  $("#profileButton").addEventListener("click", () => openPage("settings"));
  $("#dashboardCreateBtn").addEventListener("click", () => openModal("#taskModal"));
  $("#tasksCreateBtn").addEventListener("click", () => openModal("#taskModal"));
  ["#closeTaskModal", "#cancelTask"].forEach(id => $(id).addEventListener("click", () => closeModal("#taskModal")));
  ["#closeUserModal", "#cancelUser"].forEach(id => $(id).addEventListener("click", () => closeModal("#userModal")));
  $("#closeDetailModal").addEventListener("click", () => closeModal("#detailModal"));
  $$(".modal-backdrop").forEach(modal => modal.addEventListener("click", event => { if (event.target === modal) closeModal(`#${modal.id}`); }));
  document.addEventListener("keydown", event => { if (event.key === "Escape") $$(".modal-backdrop.open").forEach(modal => closeModal(`#${modal.id}`)); });

  // Create and assign a task
  $("#createTaskForm").addEventListener("submit", async event => {
    event.preventDefault();
    const body = {
      title: $("#taskTitleInput").value.trim(), description: $("#taskDescriptionInput").value.trim(),
      department_id: $("#taskDepartmentInput").value, assigned_to: $("#taskAssigneeInput").value,
      importance: $("#taskPriorityInput").value, deadline: $("#taskDeadlineInput").value
    };
    try {
      await api('/api/tasks', { method: "POST", body: JSON.stringify(body) });
      event.target.reset();
      // reset() also clears the locked department of an Officer, so set it again.
      if (currentUser.role === "Officer") $("#taskDepartmentInput").value = currentUser.department_id;
      await updateAssignees();
      $("#taskDeadlineInput").value = localToday();
      closeModal("#taskModal");
      await loadAll(); openPage("tasks"); toast("Task created and assigned successfully.");
    } catch (error) { toast(error.message); }
  });

  // Search and filters
  $("#taskSearch").addEventListener("input", renderTasks);
  $("#statusFilter").addEventListener("change", renderTasks);
  $("#priorityFilter").addEventListener("change", renderTasks);
  $("#clearFilters").addEventListener("click", () => { $("#taskSearch").value = ""; $("#statusFilter").value = ""; $("#priorityFilter").value = ""; renderTasks(); });
  $("#globalSearch").addEventListener("input", event => { openPage("tasks"); $("#taskSearch").value = event.target.value; renderTasks(); });
  document.addEventListener("click", event => {
    const detailButton = event.target.closest("[data-detail]");
    if (detailButton) openTaskDetails(detailButton.dataset.detail).catch(error => toast(error.message));
    const readButton = event.target.closest("[data-read]");
    if (readButton) api(`/api/notifications/${readButton.dataset.read}/read`, { method: "PATCH" }).then(loadAll).catch(error => toast(error.message));
    const toggleButton = event.target.closest("[data-toggle-user]");
    if (toggleButton) api(`/api/users/${toggleButton.dataset.toggleUser}/active`, { method: "PATCH", body: JSON.stringify({ active: toggleButton.dataset.active === "1" }) }).then(loadAll).catch(error => toast(error.message));
  });

  // Workflow actions: employees move work forward; reviewers approve or return it.
  $("#markAllRead").addEventListener("click", async () => {
    try { await api('/api/notifications/read-all', { method: "PATCH" }); await loadAll(); toast("All notifications marked as read."); }
    catch (error) { toast(error.message); }
  });
  $$('[data-notif-filter]').forEach(button => button.addEventListener("click", () => { activeFilter = button.dataset.notifFilter; renderNotifications(); }));

  // Attach a file to a task.
  $("#uploadForm").addEventListener("submit", async event => {
    event.preventDefault();
    const taskId = $("#uploadTaskId").value;
    const file = $("#taskDocument").files[0];
    if (!file) return;
    const formData = new FormData(); formData.append("file", file);
    try {
      await api(`/api/tasks/${taskId}/documents`, { method: "POST", body: formData });
      $("#taskDocument").value = "";
      await openTaskDetails(taskId); toast("Document uploaded successfully.");
    } catch (error) { toast(error.message); }
  });

  async function loadActivity() {
    if (!["Admin", "Officer"].includes(currentUser.role)) return;
    try {
      const rows = await api('/api/activity');
      $("#activityList").innerHTML = rows.length ? rows.map(item => `<div class="notification"><div class="notif-copy"><b>${escapeHTML(item.action)}</b><p>${escapeHTML(item.description || "")}</p><small>${escapeHTML(item.full_name)} · ${new Date(item.created_at).toLocaleString("en-IN")}</small></div></div>`).join("") : '<p class="muted">No activity has been recorded yet.</p>';
    } catch (error) { toast(error.message); }
  }

  // Add a department (administrator only).
  $("#addDepartmentBtn").addEventListener("click", async () => {
    const name = prompt("Enter the new department name:");
    if (!name || !name.trim()) return;
    try {
      await api('/api/departments', { method: "POST", body: JSON.stringify({ department_name: name.trim() }) });
      await loadFormOptions();
      toast("Department added successfully.");
    } catch (error) { toast(error.message); }
  });

  // Add an account (administrator only).
  $("#addUserBtn").addEventListener("click", () => openModal("#userModal"));
  $("#addUserForm").addEventListener("submit", async event => {
    event.preventDefault();
    const body = { full_name: $("#newUserName").value.trim(), email: $("#newUserEmail").value.trim(), password: $("#newUserPassword").value, department_id: $("#newUserDepartment").value, role_id: $("#newUserRole").value };
    try {
      await api('/api/users', { method: "POST", body: JSON.stringify(body) });
      event.target.reset(); closeModal("#userModal"); await loadAll(); toast("User account created.");
    } catch (error) { toast(error.message); }
  });
  $("#userSearch").addEventListener("input", renderUsers);
  $("#refreshDataBtn").addEventListener("click", () => loadAll().then(() => toast("Workspace refreshed.")));
  $("#textSizeSetting").addEventListener("change", event => document.body.classList.toggle("large-text", event.target.value === "large"));
  $("#saveSettingsBtn").addEventListener("click", async () => {
    try {
      // Always recover the authenticated profile before updating it.
      if (!currentUser) currentUser = await api('/api/me');
      const result = await api('/api/profile', { method: "PATCH", body: JSON.stringify({ full_name: $("#settingsName").value.trim() }) });
      currentUser.name = result.full_name;
      $("#profileName").textContent = result.full_name;
      $("#profileAvatar").textContent = initials(result.full_name);
      $("#settingsName").value = result.full_name;
      $("#settingsRole").value = currentUser.role || "";
      $("#welcomeTitle").textContent = `Welcome, ${result.full_name.split(" ")[0]}.`;
      toast("Profile updated successfully.");
    } catch (error) { toast(error.message); }
  });

  // Move task state from the task details panel using role-based actions.
  $("#detailMeta").addEventListener("click", async event => {
    const button = event.target.closest("[data-next-status]");
    if (!button) return;
    const task = tasks.find(item => Number(item.task_id) === Number(button.dataset.taskId));
    if (task) await updateTaskStatus(task, button.dataset.nextStatus);
  });

  async function start() {
    try {
      await loadAll();
      await loadFormOptions();
      openPage("dashboard");
    } catch (error) { toast(`Workspace setup: ${error.message}`); }
  }
  start();
})();
