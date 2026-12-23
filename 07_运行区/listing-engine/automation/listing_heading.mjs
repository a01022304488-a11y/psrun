import {chooseGarmentCategory, titleConflictsWithGarment, topCategoryControl} from "./top_category.mjs";
import {listingTitleRank, recommendListingTitle, setListingTitle, validTitle} from "./listing_title.mjs";

export async function prepareListingHeading(page, {category, aliases, top, title = "", refreshTitle = false}, log) {
  log("阶段 | 获取商品标题");
  const acceptsGarment = value => validTitle(value) && !titleConflictsWithGarment(value,top);
  let heading = title ? await setListingTitle(page,title) :
    await recommendListingTitle(page,log,{accept:acceptsGarment});
  if (!acceptsGarment(heading.title)) throw new Error(`商品标题与登记类目「${category}」不相符`);
  log("阶段 | 确认类目");
  let selected = await chooseGarmentCategory(page,category,aliases,log,!top);
  if (selected.changed || refreshTitle) {
    log("阶段 | 按选中类目重新生成标题");
    const rank = value => listingTitleRank(value,{category,aliases,path:selected.path,top});
    const accepted = value => rank(value) > 0;
    heading = await recommendListingTitle(page,log,{fresh:true,previous:heading.items,accept:accepted,rank});
    const checked = await page.read(topCategoryControl,{
      category,aliases,action:"read",expectedPath:selected.path,
    });
    if (!checked.ok) {
      const resolved = await chooseGarmentCategory(page,category,aliases,log,!top);
      if (resolved.path !== selected.path || !accepted(heading.title)) {
        throw new Error("新标题生成后抖店切换了类目，请核对当前标题与类目");
      }
      selected = {...resolved,changed:true};
    }
  }
  return {title:heading.title, ...selected};
}
