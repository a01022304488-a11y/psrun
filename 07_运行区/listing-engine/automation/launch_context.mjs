import {createHash} from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";

export async function readLaunch(url, {detailTest = false} = {}) {
  const params = new URL(url).searchParams;
  // Only direct legacy launches use environment variables. Scheduled jobs receive an
  // immutable set of paths through their unique module URL, including upper garments.
  const legacy = !params.has("job");
  if (detailTest && legacy) throw new Error("详情测试缺少独立任务参数");
  const job = legacy ? {
    manifest: process.env.MANIFEST || process.argv[2],
    fill: process.env.FILL, size: process.env.SIZES_JSON,
  } : JSON.parse(params.get("job"));
  if (!job?.manifest) throw new Error("缺少任务清单");
  const manifestPath = path.resolve(job.manifest);
  const directory = path.dirname(manifestPath);
  const bytes = await fs.readFile(manifestPath);
  if (!legacy && (job.detailTest !== detailTest || createHash("sha256").update(bytes).digest("hex") !== job.digest)) {
    throw new Error("任务入口不符或启动后清单内容已改变");
  }
  const manifest = JSON.parse(bytes.toString("utf8"));
  const prefix = detailTest ? "workbuddy-detail-test-" : "workbuddy-listing-";
  if (!Number.isSafeInteger(manifest.id) || !manifest.task_name?.startsWith(`${prefix}${manifest.id}-`) ||
      manifest.task_name !== path.basename(directory) || !manifest.log ||
      path.dirname(path.resolve(manifest.log)) !== directory ||
      (!legacy && (job.id !== manifest.id || job.task !== manifest.task_name))) {
    throw new Error("任务编号、批次或日志路径与任务清单不一致");
  }
  return {manifest, manifestPath, fillPath: job.fill, sizePath: job.size,
    top: params.get("top") === "1" || (legacy && process.env.LISTING_TOP === "1"),
    title: (legacy && process.env.TITLE) || manifest.title || "",
    shortTitle: (legacy && process.env.SHORT_TITLE) || manifest.short_title || ""};
}

export async function openListingSpace(manifest, log, {detailTest = false} = {}) {
  const {id, stall, style_no:style, task_name:run} = manifest;
  if (!stall?.trim() || !style?.trim() || /[\r\n]/.test(stall + style)) throw new Error("档口或款号无效");
  const base = `${stall.trim()}-${style.trim()}${detailTest ? " 详情测试" : ""}`;
  const before = await listTaskSpaces();
  const exists = name => before.some(space => space.name === name);
  const suffix = createHash("sha256").update(run).digest("hex").slice(0, 8);
  const name = exists(base) ? `${base} #${id}-${suffix}` : base;
  if (exists(run) || exists(name)) throw new Error("同一批次的任务空间已经存在");

  // Repeating one launch must not use the alternate display name to open a second editor.
  const record = path.join(path.dirname(manifest.log), "browser-space.json");
  try {
    await fs.writeFile(record, JSON.stringify({run, id, name}), {flag:"wx"});
  } catch (error) {
    if (error.code === "EEXIST") throw new Error("该批次已申请过任务空间，禁止重复启动");
    throw error;
  }
  log(`申请浏览器空间 ${name}（需求 #${id}）`);
  const task = await createTaskSpace(name, {profileId:manifest.profile || "Profile 1"});
  const entry = (await listTaskSpaces()).find(space => space.id === task.spaceId);
  if (!entry || entry.name !== name || before.some(space => space.id === task.spaceId) ||
      ["user", "agentDelegatedToUser"].includes(entry.ownership)) {
    throw new Error(`浏览器空间与本次任务不符或已转交用户，已停止 #${id}`);
  }
  const pages = await task.pages();
  if (pages.length !== 1 || pages[0].label !== "p1") throw new Error("任务空间没有唯一发品页面");
  log(`浏览器空间已核对 ${name}（空间 ${task.spaceId}）`);
  return task;
}
