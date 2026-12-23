import {readPage} from "./page_recovery.mjs";

export function inspectSkuImages({colors, bind = false}) {
  const host = document.getElementById("skuValue-颜色分类");
  const rows = [...(host?.children || [])];
  if (bind) {
    for (const row of rows) row.removeAttribute("data-codex-sku-image");
  }
  return colors.map((color, index) => {
    const matches = rows.filter(row => (row.innerText || "").replace(/\n+/g, "").replace(/请上传规格图/g, "").trim() === color);
    if (matches.length !== 1) return {color, state:"missing"};
    const [row] = matches;
    const isBusy = [...row.querySelectorAll('[role="progressbar"], .ecom-g-spin-spinning, [class*="uploading" i]')]
      .some(el => el.getClientRects().length);
    const thumb = [...row.querySelectorAll("img")].find(image => image.complete && image.naturalWidth > 100 && image.getClientRects().length
      && /^(?:https?:)?\/\//i.test(image.currentSrc || image.src || ""));
    if (!isBusy && thumb) return {color, state:"ready"};
    const inputs = [...row.querySelectorAll('input[type="file"]')].filter(input => !input.disabled);
    if (isBusy || inputs.length !== 1) return {color, state:"waiting"};
    if (bind) row.setAttribute("data-codex-sku-image", String(index));
    return {color, state:"empty"};
  });
}

export async function uploadSkuImages(page, colors, directory, log) {
  for (let start = 0; start < colors.length; start += 3) {
    const batch = colors.slice(start, start + 3);
    let rows;
    for (let attempt = 0; attempt < 24; attempt++) {
      rows = await readPage(page, inspectSkuImages, {colors:batch, bind:true});
      if (rows.every(row => ["empty", "ready"].includes(row.state))) break;
      await page.waitForTimeout(350);
    }
    const unavailable = rows.filter(row => !["empty", "ready"].includes(row.state));
    if (unavailable.length) throw new Error(`未找到 SKU 规格图上传框：${unavailable.map(row => row.color).join("、")}`);
    const uploads = rows.flatMap(({color, state}, index) => state === "empty" ? [{color, index}] : []);
    if (!uploads.length) {
      for (const color of batch) log("规格图", color, "OK(已确认现有缩略图)");
      continue;
    }
    const submissions = await Promise.allSettled(uploads.map(({color, index}) => page.setInputFiles(
      `#skuValue-颜色分类 [data-codex-sku-image="${index}"] input[type="file"]:not([disabled])`, [`${directory}/${color}.jpg`],
    )));
    log("规格图批次已提交", uploads.map(entry => entry.color).join("、"));
    for (let attempt = 0; attempt < 60; attempt++) {
      rows = await readPage(page, inspectSkuImages, {colors:batch});
      if (rows.every(row => row.state === "ready")) break;
      await page.waitForTimeout(500);
    }
    const missing = rows.filter(row => row.state !== "ready");
    for (const row of rows) log("规格图", row.color, row.state === "ready" ? "OK" : "FAIL");
    if (missing.length) {
      const failed = new Set(uploads.filter((_, i) => submissions[i].status === "rejected").map(row => row.color));
      const labels = missing.map(row => `${row.color}${failed.has(row.color) ? "（提交未确认）" : ""}`);
      throw new Error(`规格图未确认：${labels.join("、")}`);
    }
  }
}
