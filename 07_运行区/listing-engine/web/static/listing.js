(() => {
  const selected = new Set();
  const byId = id => document.getElementById(id);
  const choices = [...document.querySelectorAll(".listing-choice")];
  const rows = new Map([...document.querySelectorAll("[data-pid]")].map(row => [Number(row.dataset.pid), row]));
  const labels = {queued:"排队中", launching:"启动中", running:"上架中", published:"已发布（下架）",
    failed:"上架失败", review:"发布待核对", canceled:"已取消"};
  const activeStates = new Set(["queued", "launching", "running"]);
  const issueDefaults = {
    failed:"未收到具体原因，请查看本次上架日志。",
    review:"请先在抖店商品管理核对发布结果，避免重复发布。"
  };
  let queueRequest = 0;
  let lastIssueIds = new Set();
  const previousListingStates = new Set(["已上架", "已发布（下架）", "发布待核对"]);
  const materialLabels = {queued:"排队中", running:"生成中", succeeded:"已生成", failed:"生成失败"};
  let submitting = false;
  let materialBatch;
  let materialRequest = 0;
  let lastMaterialStatus;

  function message(text, warn = false) {
    const el = byId("listing-message");
    el.textContent = text;
    el.hidden = !text;
    el.classList.toggle("warn", warn);
  }

  function syncSelection() {
    byId("selected-count").textContent = selected.size ? `已选 ${selected.size} 个` : "未选择";
    for (const id of ["generate-selected", "queue-selected"]) byId(id).disabled = !selected.size || submitting;
    const selectAll = byId("select-all");
    if (selectAll) {
      selectAll.checked = choices.length > 0 && choices.length === selected.size;
      selectAll.indeterminate = selected.size > 0 && selected.size < choices.length;
    }
  }

  async function request(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok && !data.rejected) throw new Error(data.msg || data.error || "请求失败");
    return data;
  }

  const logDialog = byId("listing-logs");
  const logRun = byId("log-run");
  const logLines = byId("log-lines");
  const logWarning = byId("log-warning");
  const logProgress = byId("log-progress");
  let logProject, logTimer, logRequest;

  function stopLogs() {
    clearTimeout(logTimer);
    logRequest?.abort();
  }

  function openLogs(id) {
    logProject = Number(id);
    byId("log-heading").textContent = `上架日志 · #${logProject}`;
    logRun.replaceChildren(new Option("最新记录", ""));
    logRun.disabled = true;
    logDialog.showModal();
    loadLogs(true);
  }

  // Empty value tracks the latest attempt, including the time before its first log file.
  function setLogRuns(runs, latest) {
    const options = [["", "最新记录"]];
    for (const item of runs) {
      if (item.id === latest) options[0][1] += ` · ${item.label}`;
      else options.push([item.id, item.label]);
    }
    if (logRun.options.length !== options.length ||
        options.some(([key, text], i) => logRun.options[i].value !== key || logRun.options[i].text !== text)) {
      logRun.replaceChildren(...options.map(([key, text]) => new Option(text, key)));
    }
    logRun.disabled = options.length < 2;
  }

  async function loadLogs(reset = false) {
    stopLogs();
    logRequest = new AbortController();
    const {signal} = logRequest;
    const id = logProject;
    const run = logRun.value;
    if (reset) {
      byId("log-stage").textContent = "正在读取…";
      byId("log-count").textContent = "";
      logWarning.hidden = logProgress.hidden = true;
      logLines.textContent = "";
    }
    try {
      const query = run ? `?run=${encodeURIComponent(run)}` : "";
      const data = await request(`/p/${id}/listing-logs${query}`, {signal, cache:"no-store"});
      if (signal.aborted || !logDialog.open) return;
      if (!data.ok) throw new Error(data.msg || data.error || "暂时无法读取日志");
      if (Number(data.project_id) !== id || (run && data.selected !== run)) {
        throw new Error("日志与所选记录不符，请刷新重试");
      }
      byId("log-heading").textContent = [`上架日志 · #${id}`, data.stall, data.style_no].filter(Boolean).join(" · ");

      if (!run) setLogRuns(data.runs, data.selected);
      const live = !run && data.active;
      const progress = live && data.progress;
      logProgress.hidden = !progress || !progress.stage;
      logProgress.value = progress?.pct || 0;
      byId("log-stage").textContent = run ? "历史记录" :
        [data.status, progress?.stage, !logProgress.hidden && `${logProgress.value}%`].filter(Boolean).join(" · ");
      const lines = data.lines.slice();
      if (data.error && !lines.length) lines.push(data.error);
      byId("log-count").textContent = `${lines.length} 行${live ? " · 自动刷新中" : ""}`;
      const warning = data.error || "";
      logWarning.textContent = /task space named.*already exists/i.test(warning) ?
        "浏览器任务空间重名，本次启动已停止。" :
        /control of this task space is with the user/i.test(warning) ?
        "浏览器控制权已转交用户。若已点击发布，请核对商品管理中的结果。" : warning;
      logWarning.hidden = !data.error;
      const text = lines.join("\n") || (live ? "等待本次任务输出日志…" : "暂无上架日志");
      if (logLines.textContent !== text) {
        const follow = reset || logLines.scrollHeight - logLines.clientHeight - logLines.scrollTop < 12;
        const top = logLines.scrollTop;
        logLines.textContent = text;
        logLines.scrollTop = follow ? logLines.scrollHeight : top;
      }
      if (live) logTimer = setTimeout(loadLogs, 2500);
    } catch (error) {
      if (signal.aborted || !logDialog.open) return;
      byId("log-stage").textContent = "日志读取失败";
      byId("log-count").textContent = "";
      logProgress.hidden = true;
      logWarning.textContent = error.message || "请刷新重试";
      logWarning.hidden = false;
      if (!run) logTimer = setTimeout(loadLogs, 5000);
    }
  }
  logRun.onchange = () => loadLogs(true);
  byId("log-refresh").onclick = () => loadLogs();
  byId("log-bottom").onclick = () => { logLines.scrollTop = logLines.scrollHeight; };
  byId("log-close").onclick = () => logDialog.close();
  logDialog.onclose = () => { if (!logDialog.open) stopLogs(); };

  async function enqueue(ids) {
    if (submitting || !ids.length || !confirm(`将 ${ids.length} 个需求加入上架队列？校验通过后将创建商品并以「下架」状态发布。`)) return;
    submitting = true;
    syncSelection();
    try {
      const data = await request("/api/listing-queue", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({ids})});
      const rejected = data.rejected || [];
      message([data.accepted?.length ? `已提交 ${data.accepted.length} 个需求` : "没有需求入队",
        ...rejected.map(row => `#${row.id} ${row.message}`)].join("，"), !!rejected.length);
      for (const {id} of data.accepted || []) {
        selected.delete(id);
        const input = rows.get(id)?.querySelector(".listing-choice");
        if (input) input.checked = false;
      }
      await loadQueue();
    } catch (error) {
      message(error.message, true);
    } finally {
      submitting = false;
      syncSelection();
    }
  }

  function resultText(item) {
    if (activeStates.has(item.state)) return item.progress?.stage || item.stage || "";
    const reason = item.message || issueDefaults[item.state] || "";
    const stage = item.stage || item.progress?.stage;
    return [stage && !reason.startsWith(stage) && stage, reason].filter(Boolean).join(" · ");
  }

  function queueRow(item) {
    const el = document.createElement("div");
    el.className = "listing-queue-row";
    el.dataset.state = item.state;
    const title = document.createElement("div");
    const link = document.createElement("a");
    link.href = `/p/${item.project_id}`;
    if (new URLSearchParams(location.search).has("embed")) link.href += "?embed=1";
    link.className = "listing-item-name";
    link.textContent = `#${item.project_id}${item.style_no ? ` · ${item.style_no}` : ""}`;
    link.onclick = event => openInTab(`/p/${item.project_id}`, `需求 #${item.project_id}`, event);
    const detail = document.createElement("span");
    detail.className = "listing-muted";
    detail.textContent = resultText(item) || item.stall || "";
    title.append(link, detail);
    const state = document.createElement("div");
    state.className = "listing-queue-tag";
    state.dataset.state = item.state;
    state.textContent = labels[item.state] || "";
    const actions = document.createElement("div");
    actions.className = "listing-row-actions";
    const logs = document.createElement("button");
    logs.type = "button";
    logs.className = "listing-text-link";
    logs.setAttribute("aria-haspopup", "dialog");
    logs.setAttribute("aria-label", `查看需求 ${item.project_id} 的上架日志`);
    logs.textContent = "日志";
    logs.onclick = () => openLogs(item.project_id);
    actions.append(logs);
    if (item.state === "queued") {
      const cancel = document.createElement("button");
      cancel.className = "listing-text-link queue-cancel";
      cancel.textContent = "取消";
      cancel.onclick = async () => {
        try {
          await request(`/p/${item.project_id}/stop-launch`, {method:"POST"});
          await loadQueue();
        } catch (error) { message(error.message, true); }
      };
      actions.append(cancel);
    }
    state.append(actions);
    el.append(title, state);
    if (item.progress && item.state === "running") {
      const bar = document.createElement("progress");
      bar.className = "listing-queue-bar";
      bar.max = 100;
      bar.value = item.progress.pct || 0;
      bar.setAttribute("aria-label", `需求 ${item.project_id} 上架进度`);
      el.append(bar);
    }
    return el;
  }

  async function loadQueue() {
    const requestId = ++queueRequest;
    const data = await request("/api/listing-queue", {cache:"no-store"});
    if (requestId !== queueRequest) return;
    // 历史列表只有最近 12 条。清单的异常按需求编号读取，重试时以新任务为准。
    const items = new Map([...(data.older || []), ...(data.issues || [])].map(item => [item.project_id, item]));
    const active = data.items.filter(item => activeStates.has(item.state));
    const recent = data.items.filter(item => !activeStates.has(item.state)).map(item => {
      const issue = items.get(item.project_id);
      return issue?.state === item.state ? {...item, ...issue} : item;
    });
    for (const item of [...recent, ...active]) items.set(item.project_id, item);
    const positions = new Map(active.filter(item => item.state === "queued").map((item, i) => [item.project_id, i + 1]));
    byId("queue-summary").textContent = `${data.running} 个运行 · ${data.queued} 个等待`;
    byId("queue-capacity").textContent = `${data.running} / ${data.limit}`;
    byId("queue-items").replaceChildren(...active.map(queueRow));
    if (!active.length) {
      const empty = document.createElement("div");
      empty.className = "listing-queue-empty";
      empty.textContent = "当前没有上架任务";
      byId("queue-items").append(empty);
    }
    const history = byId("queue-history");
    history.hidden = !recent.length;
    const issues = recent.filter(item => issueDefaults[item.state]);
    byId("queue-issue-count").textContent = issues.length ? ` · ${issues.length} 个需处理` : "";
    if (issues.some(item => !lastIssueIds.has(item.project_id))) history.open = true;
    lastIssueIds = new Set(issues.map(item => item.project_id));
    byId("queue-history-items").replaceChildren(...recent.map(queueRow));
    for (const [id, row] of rows) {
      const job = items.get(id);
      if (job?.project_status && !activeStates.has(job.state)) row.dataset.baseStatus = job.project_status;
      const base = row.dataset.baseStatus;
      const state = job?.state || "";
      row.querySelector(".listing-state").dataset.state = state;
      const previous = ["failed", "canceled"].includes(state) && previousListingStates.has(base);
      const label = state === "published" ? job.project_status || labels[state] : labels[state];
      row.querySelector("[data-row-status]").textContent = previous ?
        `${label} · 此前${base}` : label || base || "待上架";
      row.querySelector("[data-row-stage]").textContent = positions.has(id) ? `第 ${positions.get(id)} 位` :
        job ? resultText(job) : "";
      const button = row.querySelector(".row-queue");
      button.hidden = activeStates.has(state) || (!job && base === "上架中");
      button.textContent = previousListingStates.has(base) ? "再次入队" : "入队";
    }
  }

  function materialDetail(item, steps) {
    if (item.state === "running" && item.step) {
      return `${item.step}/${steps.length} · ${steps[item.step - 1]}`;
    }
    return item.message || "";
  }

  function materialRow(item, steps) {
    const row = document.createElement("div");
    row.className = "listing-generation-row";
    const info = document.createElement("div");
    const link = document.createElement("a");
    const target = `/p/${item.project_id}`;
    link.href = target;
    link.className = "listing-item-name";
    link.textContent = [`#${item.project_id}`, item.stall, item.style_no].filter(Boolean).join(" · ");
    link.onclick = event => openInTab(target, `需求 #${item.project_id}`, event);
    const detail = document.createElement("span");
    detail.className = "listing-muted";
    detail.textContent = materialDetail(item, steps);
    detail.hidden = !detail.textContent;
    info.append(link, detail);
    const state = document.createElement("span");
    state.dataset.state = item.state;
    state.textContent = materialLabels[item.state];
    row.append(info, state);
    return row;
  }

  async function loadMaterials() {
    const version = ++materialRequest;
    const url = materialBatch ? `/api/material-jobs?batch=${encodeURIComponent(materialBatch)}` : "/api/material-jobs";
    const data = await request(url);
    if (version !== materialRequest) return;
    const rendered = JSON.stringify(data);
    if (rendered === lastMaterialStatus) return;

    const panel = byId("material-batch");
    panel.hidden = !data.items.length;
    if (data.items.length) {
      const counts = {queued:0, running:0, succeeded:0, failed:0};
      for (const item of data.items) counts[item.state]++;
      const complete = counts.succeeded + counts.failed;
      byId("material-completed").textContent = `已完成 ${complete} / ${data.items.length}`;
      const progress = byId("material-progress");
      progress.max = data.items.length;
      progress.value = complete;
      for (const [state, count] of Object.entries(counts)) {
        panel.querySelector(`[data-count="${state}"]`).textContent = `${materialLabels[state]} ${count}`;
      }
      byId("material-items").replaceChildren(...data.items.map(item => materialRow(item, data.steps)));
    }
    for (const item of data.projects) {
      const row = rows.get(item.project_id);
      if (!row) continue;
      const status = row.querySelector(".listing-material");
      const detail = row.querySelector("[data-material-detail]");
      const label = materialLabels[item.state];
      const showingJob = item.gen_status === label || (item.state === "queued" && item.gen_status === "生成中");
      status.textContent = showingJob ? label : item.gen_status;
      status.dataset.ready = String(status.textContent === "已生成");
      status.dataset.state = showingJob ? item.state : "";
      detail.textContent = showingJob ? materialDetail(item, data.steps) : "";
      detail.title = detail.textContent;
      detail.hidden = !detail.textContent;
    }
    lastMaterialStatus = rendered;
  }

  byId("select-all")?.addEventListener("change", event => {
    for (const input of choices) {
      input.checked = event.target.checked;
      if (input.checked) selected.add(Number(input.value));
      else selected.delete(Number(input.value));
    }
    syncSelection();
  });
  for (const input of choices) input.addEventListener("change", () => {
    if (input.checked) selected.add(Number(input.value));
    else selected.delete(Number(input.value));
    syncSelection();
  });
  for (const [id, row] of rows) {
    row.querySelector(".row-queue").onclick = () => enqueue([id]);
    row.querySelector(".row-logs").onclick = () => openLogs(id);
  }
  byId("queue-selected").onclick = () => enqueue([...selected]);
  byId("generate-selected").onclick = async () => {
    if (submitting || !selected.size) return;
    submitting = true;
    syncSelection();
    const ids = [...selected];
    message("正在提交资料生成任务…");
    try {
      const data = await request("/api/material-jobs", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({ids})});
      const rejected = data.rejected || [];
      message(rejected.map(item => `#${item.id} ${item.message}`).join("，"), !!rejected.length);
      if (data.batch) {
        materialBatch = data.batch;
        byId("material-batch").querySelector("details").open = true;
        await loadMaterials();
      }
    } catch (error) {
      message(error.message, true);
    } finally {
      submitting = false;
      syncSelection();
    }
  };

  async function pollListingQueue() {
    try { await loadQueue(); }
    catch { byId("queue-summary").textContent = "暂时无法读取队列"; }
    setTimeout(pollListingQueue, 3500);
  }
  async function pollMaterials() {
    try { await loadMaterials(); }
    catch { byId("material-completed").textContent = "暂时无法读取进度，正在重试"; lastMaterialStatus = undefined; }
    setTimeout(pollMaterials, 1800);
  }
  syncSelection();
  pollListingQueue();
  pollMaterials();
})();
