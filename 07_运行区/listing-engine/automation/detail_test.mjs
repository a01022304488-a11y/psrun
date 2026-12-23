// Isolated trial. No import of the listing flow and no action beyond the material page.
import {appendFileSync} from "node:fs";
import fs from "node:fs/promises";
import path from "node:path";
import {readLaunch, openListingSpace} from "./launch_context.mjs";
import {recoverablePage} from "./page_recovery.mjs";
import {uploadListingImages} from "./material_uploads.mjs";
import {waitForDetailTestControls} from "./detail_test_controls.mjs";

const {manifest} = await readLaunch(import.meta.url, {detailTest:true});
const start = Date.now();
function log(...parts) {
  appendFileSync(manifest.log, "[+" + Math.round((Date.now() - start) / 1000) + "s] " + parts.join(" ") + "\n", "utf8");
}

try {
  const dir = path.join(manifest.src, "790");
  const detailPhotos = (await fs.readdir(dir, {withFileTypes:true}))
    .filter(file => file.isFile() && /\.(jpe?g|png)$/i.test(file.name))
    .map(file => file.name).sort((a, b) => a.localeCompare(b, "zh-CN", {numeric:true}))
    .map(name => path.join(dir, name));
  const mainPhotos = [1, 2, 3, 4, 5].map(n => path.join(manifest.src, "主图" + n + ".jpg"));
  if (detailPhotos.length !== manifest.count || !detailPhotos.length) throw new Error("详情图数量有变化，请刷新后再测试");
  await Promise.all(mainPhotos.map(file => fs.access(file)));
  log("仅测试主图及详情图上传，不生成、不发布商品");
  const task = await openListingSpace(manifest, log, {detailTest:true});
  const page = recoverablePage(task.page("p1"), log);
  await page.goto("https://fxg.jinritemai.com/ffa/g/create", {timeout:90000});
  await waitForDetailTestControls(page);
  log("主图、详情图和更多资料上传控件已就绪");
  await page.bindDocument();
  await uploadListingImages(page, {mainPhotos, detailPhotos, log});
  await task.finish({keep:[page.label]});
  log("详情上传测试结束，已保留素材页供核对，未发布商品");
} catch (error) {
  log("测试中断", String(error.message).split("\n")[0]);
  throw error;
}
