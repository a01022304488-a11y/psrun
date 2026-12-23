import {uploadSupplementalMaterials} from "./material_uploads.mjs";

// Send the specification separately. File picker order within a batch does
// not establish the order in which the platform processes those files.
export async function uploadOrderedMaterials(page, {tag, spec, remaining, log}) {
  if (!tag || !spec || remaining?.length !== 3 || remaining.some(file => !file)) {
    throw new Error("请提供吊牌、商品规格、尺码、价格库存编码和基础信息表");
  }
  await uploadSupplementalMaterials(page, [tag, spec], log);
  log("商品规格表上传已确认，开始上传其余三份表格");
  await uploadSupplementalMaterials(page, remaining, log, {batch:true});
}
