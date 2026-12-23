import path from "node:path";
import {stat} from "node:fs/promises";
import {checkImageOrder} from "./material_uploads.mjs";
import {dispatchOnce, readPage} from "./page_recovery.mjs";

// Runs inside the browser. A completed upload may remove the original file input.
export function inspectEditorMedia({kind, slot = 0, bind = false, batch = false}) {
  const fieldName = {video:"主图视频", ratio:"主图3:4", white:"白底图"}[kind];
  const visible = el => el.getClientRects().length > 0;
  const fields = [...document.querySelectorAll(`[attr-field-id="${fieldName}"]`)].filter(visible);
  if (fields.length !== 1) return {state:"missing", reason:`未找到唯一的「${fieldName}」区域`};
  const field = fields[0];
  const progressSelector = '[role="progressbar"], [class*="item-loading"], [class*="item-uploading"], [class*="item-processing"], .ecom-g-spin-spinning';
  const failureSelector = '[class*="item-error"], [class*="item-fail"], .ecom-g-zform-item-explain-error';
  const uploading = scope => [...scope.querySelectorAll(progressSelector)].some(visible)
    || /上传中|正在上传|转码中|正在转码|视频处理中/.test(scope.innerText || "");
  const uploadInput = scope => {
    const inputs = [...(scope?.querySelectorAll('input[type="file"]') || [])].filter(input => !input.disabled && (
      kind === "video" ? /(?:\.mp4\b|video\/)/i.test(input.accept) : /image\/|\.(?:jpe?g|png)/i.test(input.accept)
    ));
    return inputs.length === 1 ? inputs[0] : null;
  };
  const mark = (input, tag) => {
    for (const previous of field.querySelectorAll(`[data-codex-editor-upload="${tag}"]`)) {
      if (previous !== input) previous.removeAttribute("data-codex-editor-upload");
    }
    input.setAttribute("data-codex-editor-upload", tag);
  };
  const images = scope => [...scope.querySelectorAll("img")].filter(image => visible(image)
    && /^(?:https?:)?\/\//i.test(image.currentSrc || image.src || "")
    && !image.closest('[class*="examples__"], [class*="guideExample"], [class*="uploading" i]')
    && !/示例$/.test(image.alt || ""));
  const thumbnail = scope => images(scope).find(image => image.complete && image.naturalWidth > 100);
  const failure = scope => {
    const text = (scope.innerText || "").split("\n").map(line => line.trim())
      .find(line => /上传失败|转码失败|上传超时|视频处理失败|格式不支持|不支持此格式/.test(line));
    return text || [...scope.querySelectorAll(failureSelector)].filter(visible)
      .map(el => (el.innerText || el.textContent || "").trim()).find(Boolean);
  };

  let scope = field;
  if (kind === "ratio") {
    const list = field.querySelector('[class*="batchImageUpload__"] ul');
    const slots = [...(list?.children || [])].filter(item =>
      item.querySelector(`input[type="file"], img, ${progressSelector}, ${failureSelector}`));
    if (batch) {
      const previews = slots.map(item => {
        const img = thumbnail(item);
        return img ? {src:img.currentSrc || img.src, names:[img.alt, img.title, img.src,
          img.closest("[title]")?.title, img.closest("[data-filename]")?.dataset.filename].filter(Boolean)} : null;
      });
      const count = previews.filter(Boolean).length;
      const present = slots.filter(item => images(item).length).length;
      const rejected = failure(field);
      if (rejected) return {state:"failed", count, present, reason:rejected.slice(0,180)};
      if (uploading(field)) return {state:"pending", count, present, reason:"平台正在上传或更新预览"};
      if (previews.length === 5 && count === 5) return {state:"ready", count, present, previews};
      if (present) return {state:"waiting", count, present, reason:"等待五个位置的有效缩略图"};
      const input = uploadInput(slots[0]);
      if (input?.multiple && (slots.length === 1 || slots.length === 5)) {
        if (bind) mark(input, "ratio-batch");
        return {state:"empty", count, present};
      }
      if (slots.length === 5 && slots.every(item => uploadInput(item))) {
        return {state:"single", count, present, reason:"当前表单只提供分开的单张入口"};
      }
      return {state:"missing", count, present, reason:"主图3:4上传入口未加载齐"};
    }
    if (slots.length !== 5) {
      if (uploading(field)) return {state:"pending", reason:"辅助图组件正在更新"};
      return {state:"missing", reason:`主图3:4区域的5个图片位置未加载齐（识别 ${slots.length} 个）`};
    }
    scope = slots[slot];
    if (!scope) return {state:"missing", reason:"找不到指定的辅助图位置"};
  }

  const input = uploadInput(scope);
  if (input && bind) mark(input, `${kind}-${slot}`);
  const canUpload = !!input;
  const rejected = failure(scope);
  if (rejected) return {state:"failed", canUpload, reason:rejected.slice(0,180)};

  if (uploading(scope)) return {state:"pending", canUpload, reason:"平台正在上传或处理"};
  if (kind === "video") {
    const card = [...field.querySelectorAll('[class*="item-success"]')].find(visible);
    if (card) return {state:"ready", canUpload, evidence:"主图视频上传成功卡片"};
    const player = [...field.querySelectorAll("video")].find(video => {
      const url = video.currentSrc || video.getAttribute("src") || video.querySelector("source[src]")?.getAttribute("src") || "";
      return visible(video) && /^(?:https?:)?\/\//i.test(url) && video.readyState >= 1 && !video.error;
    });
    if (player && !canUpload) return {state:"ready", canUpload, evidence:"主图视频播放器已识别"};
  } else {
    const image = thumbnail(scope);
    if (image) {
      const state = {state:"ready", canUpload, evidence:"当前图片位置的已上传缩略图"};
      if (kind === "white") state.preview = new URL(image.currentSrc || image.src).pathname.split("~")[0];
      return state;
    }
    if (kind === "white" && images(scope).length) {
      return {state:"pending", canUpload, reason:"白底图预览尚未加载完成"};
    }
  }
  return {state: canUpload ? "empty" : "waiting", canUpload, reason:canUpload ? "等待上传回读" : "等待平台更新预览"};
}

async function uploadRatioBatch(page, files, log) {
  const observe = (bind = false) => readPage(page, inspectEditorMedia, {kind:"ratio", batch:true, bind});
  let state;
  for (let attempt = 0; attempt < 30; attempt++) {
    state = await observe(true);
    if (state.present) throw new Error("主图3:4已有图片，无法确认是本次文件");
    if (state.state === "failed") throw new Error(state.reason);
    if (state.state === "single") {
      log("3:4 图当前只支持单张入口，按位置上传");
      return false;
    }
    if (state.state === "empty") break;
    await page.waitForTimeout(400);
  }
  if (state.state !== "empty") throw new Error(state.reason);

  await dispatchOnce(page, () => page.setInputFiles('[data-codex-editor-upload="ratio-batch"]', files));
  log("3:4 图已提交 5 张（批量）");
  for (let attempt = 0; attempt < 120; attempt++) {
    state = await observe();
    if (state.state === "ready") {
      checkImageOrder(state.previews, files, "3:4 图");
      const markers = state.previews.map(preview => Number(preview.src.match(/sx_(\d+)/)?.[1]));
      if (markers.every(Boolean)) {
        const sizes = await Promise.all(files.map(async file => (await stat(file)).size));
        // Some CDN variants report the transformed size. Compare only when the markers identify our originals.
        const identifiable = markers.every(size => sizes.includes(size));
        if (identifiable && markers.some((size, index) => size !== sizes[index])) throw new Error("主图3:4图片顺序与提交顺序不一致");
      }
      log("3:4 图上传确认 5/5（批量）");
      return true;
    }
    if (state.state === "failed") break;
    if (attempt > 0 && attempt % 20 === 0) log("3:4 图等待平台确认", `${state.count || 0}/5`);
    await page.waitForTimeout(750);
  }
  throw new Error(`主图3:4批量上传未确认 ${state.count || 0}/5：${state.reason}`);
}

export async function uploadSourceWhiteImage(page, sourceDirectory, log) {
  for (const stem of ["800白底", "白底"]) {
    for (const extension of ["jpg", "jpeg", "png"]) {
      const file = path.join(sourceDirectory, `${stem}.${extension}`).replace(/\\/g, "/");
      let info;
      try {
        info = await stat(file);
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
        continue;
      }
      if (info.isFile()) return uploadEditorMedia(page, {kind:"white", files:file, log});
    }
  }
  const state = await readPage(page, inspectEditorMedia, {kind:"white"});
  if (state.state === "ready" || state.state === "pending") {
    throw new Error("页面已有白底图，但素材目录没有 800白底 或 白底 图片，无法完成替换");
  }
}

export async function uploadEditorMedia(page, {kind, files, log}) {
  const filenames = Array.isArray(files) ? files : [files];
  const label = {video:"视频", ratio:"3:4 图", white:"白底"}[kind];
  const expected = kind === "ratio" ? 5 : 1;
  const retryable = state => state.state === "failed" && state.canUpload &&
    /网络异常|网络错误|网络连接中断|上传超时|服务暂不可用/.test(state.reason);
  if (!label || filenames.length !== expected || filenames.some(file => !file)) throw new Error(`编辑页${label || "素材"}文件数量不符`);
  if (kind === "ratio" && await uploadRatioBatch(page, filenames, log)) return;

  for (const [slot, file] of filenames.entries()) {
    const current = kind === "ratio" ? `${label} ${slot + 1}/${expected}` : label;
    const observe = (bind = false) => readPage(page, inspectEditorMedia, {kind, slot, bind});
    let state;
    let sawVideoPreview = false;
    let wasEmpty = false;
    let inputReady = false;
    let originalWhitePreview = "";
    for (let attempt = 0; attempt < 30; attempt++) {
      state = await observe(true);
      if (state.state === "ready") {
        if (kind === "white") {
          if (state.canUpload && state.preview) {
            originalWhitePreview = state.preview;
            inputReady = true;
            log("白底图栏已有预填预览，提交当前需求的白底素材");
            break;
          }
        } else if (kind === "video") {
          if (!sawVideoPreview) {
            log("视频上传前检测到预览，复查视频栏", state.evidence);
            sawVideoPreview = true;
          }
        } else {
          throw new Error(`${current}已有预览，无法确认来自本次文件`);
        }
      }
      if (state.state === "failed") throw new Error(`${current}：${state.reason}`);
      const empty = state.state === "empty" && state.canUpload;
      if (empty && (kind !== "video" || wasEmpty)) {
        inputReady = true;
        break;
      }
      wasEmpty = empty;
      await page.waitForTimeout(400);
    }
    if (!inputReady) {
      if (state.state === "ready") {
        if (kind === "white") throw new Error("白底图已有预填预览，但替换入口未就绪");
        const evidence = state.evidence ? `（${state.evidence}）` : "";
        throw new Error(`${current}已有预览，无法确认来自本次文件${evidence}`);
      }
      const reason = state.state === "empty" ? "上传入口状态尚未稳定" : state.reason;
      throw new Error(`${current}上传入口未就绪：${reason}`);
    }
    if (sawVideoPreview) log("视频预览已消失，上传入口已确认");

    const received = state => state.state === "ready" &&
      (!originalWhitePreview || (state.preview && state.preview !== originalWhitePreview));
    let confirmed = false;
    for (let submission = 0; submission < 2; submission++) {
      if (submission === 1) {
        state = await observe(true);
        if (received(state)) { confirmed = true; break; }
        if (!(state.state === "empty" && state.canUpload) && !retryable(state)) break;
        log(`${current}遇到暂时的网络错误，重试一次`, state.reason);
      }
      const selector = `[data-codex-editor-upload="${kind}-${slot}"]`;
      await dispatchOnce(page, () => page.setInputFiles(selector, [file]));
      log(`${current}已提交，等待平台确认`, path.basename(file));
      const attempts = kind === "video" ? 160 : 65;
      for (let attempt = 0; attempt < attempts; attempt++) {
        state = await observe();
        if (received(state)) { confirmed = true; break; }
        if (state.state === "failed") break;
        if (attempt > 0 && attempt % 20 === 0) log(`${current}等待平台确认`, state.reason);
        await page.waitForTimeout(750);
      }
      if (confirmed) break;
      if (!retryable(state)) break;
    }
    if (!confirmed) {
      const detail = originalWhitePreview && state.preview === originalWhitePreview
        ? "页面仍显示原白底预览" : state.reason;
      const reason = state.state === "failed" ? state.reason : `等待超时，${detail || "未取得有效回执"}`;
      throw new Error(`${current}上传未确认：${reason}`);
    }
    log(`${current}上传确认`, state.evidence);
  }
}
