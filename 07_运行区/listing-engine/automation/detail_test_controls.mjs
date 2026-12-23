import {locateMaterialInputs} from "./material_uploads.mjs";
import {readPage} from "./page_recovery.mjs";

export async function waitForDetailTestControls(page) {
  async function verifyNewProductPage() {
    const url = new URL(await page.url());
    if (url.origin !== "https://fxg.jinritemai.com" || url.pathname !== "/ffa/g/create" ||
        url.searchParams.has("product_id")) {
      throw new Error("当前页面不是抖店的新建商品素材页，已停止测试");
    }
  }

  await verifyNewProductPage();
  let waitError;
  try {
    await page.waitForFunction(locateMaterialInputs, {readyOnly:true}, {timeout:30000});
  } catch (error) {
    waitError = error;
  }
  await verifyNewProductPage();
  const controls = await readPage(page, locateMaterialInputs);
  if (!controls.ok) {
    const missing = [["main", "商品主图"], ["detail", "商品详情"], ["extra", "更多资料"]]
      .filter(([key]) => !controls[key]).map(([, label]) => label);
    throw new Error(`素材上传区未就绪，缺少${missing.join("、")}控件`, {cause:waitError});
  }
}
