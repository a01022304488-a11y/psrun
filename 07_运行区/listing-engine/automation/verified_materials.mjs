import fs from "node:fs/promises";
import path from "node:path";
import {supplementalUploadState, uploadedImagePreviews} from "./material_uploads.mjs";

// Only a controlled continuation can provide a previous run and its live document identity.
export async function resumeMaterialSpace(manifest, log) {
  const {run, spaceId} = manifest.resume_materials;
  const root = path.dirname(manifest.log);
  if (!run.startsWith("workbuddy-listing-" + manifest.id + "-") || path.basename(run) !== run ||
      run === manifest.task_name) throw new Error("原批次编号不符");
  const previous = path.join(path.dirname(root), run);
  const binding = JSON.parse(await fs.readFile(path.join(previous, "browser-space.json"), "utf8"));
  const history = await fs.readFile(path.join(previous, "run.log"), "utf8");
  const original = JSON.parse(await fs.readFile(path.join(previous, manifest.binding.stem + "-manifest.json"), "utf8"));
  if (binding.run !== run || binding.id !== manifest.id || original.task_name !== run ||
      JSON.stringify(original.binding) !== JSON.stringify(manifest.binding) ||
      !history.includes("浏览器空间已核对 " + binding.name + "（空间 " + spaceId + "）") ||
      !history.includes("商品规格表上传已确认") || !history.includes("ABORT ") ||
      /准备点击发布商品|已点击发布商品|PUBLISH_CONFIRMED|编辑页就绪/.test(history)) {
    throw new Error("原任务资料不符或已离开材料阶段，停止续跑");
  }
  const space = (await listTaskSpaces()).find(s => String(s.id) === String(spaceId) && s.name === binding.name);
  if (!space || space.ownership !== "agent") throw new Error("原任务空间已关闭或已交由用户控制");
  const task = await useTaskSpace(binding.name);
  const pages = await task.pages();
  if (task.spaceId !== space.id || pages.length !== 1 || pages[0].label !== "p1") throw new Error("原页面不唯一");
  await fs.writeFile(path.join(previous, "continued-by.txt"), manifest.task_name, {flag:"wx"});
  await fs.writeFile(path.join(root, "browser-space.json"), JSON.stringify({...binding, run:manifest.task_name}), {flag:"wx"});
  log("已绑定原浏览器空间", binding.name, "原任务", run);
  return task;
}

export async function verifyUploadedMaterials(page, {startedAt, shop}, details, extra) {
  const check = await page.read(() => {
    const names = key => [...document.querySelectorAll('[data-codex-material-list=' + key + '] button[aria-label^="删除"]')]
      .map(e => e.getAttribute("aria-label").slice(2));
    return {origin:location.origin, path:location.pathname, product:new URL(location.href).searchParams.has("product_id"),
      startedAt:performance.timeOrigin, heading:document.body.innerText.split("\n").slice(0,10),
      details:names("xg-ndet"), extra:names("xg-nmore")};
  });
  if (check.origin !== "https://fxg.jinritemai.com" || check.path !== "/ffa/g/create" || check.product ||
      !shop || !check.heading.includes(shop) || check.startedAt !== startedAt) throw new Error("原店铺或发品页面已改变");
  const expected = details.map(f => path.win32.basename(f));
  const files = extra.map(f => path.win32.basename(f));
  const main = await page.read(uploadedImagePreviews, "#xg-nmain");
  const images = await page.read(uploadedImagePreviews, "#xg-ndet");
  const state = await page.read(supplementalUploadState, {names:files.slice(1)});
  if (main?.length !== 5 || images?.length !== details.length || !details.length ||
      JSON.stringify(expected) !== JSON.stringify(check.details)) throw new Error("主图、详情图数量或顺序不符");
  if (files.length !== 5 || check.extra.length !== files.length || !files.every(f => check.extra.includes(f)) ||
      !state.ok || state.busy || state.images.length !== 1) throw new Error("吊牌或四份表格未全部核对成功");
}
