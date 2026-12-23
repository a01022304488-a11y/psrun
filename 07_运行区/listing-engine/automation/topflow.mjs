// The upper-garment entry point uses the same uploads, SKU checks and publishing pipeline.
const entry = new URL("./newflow.mjs", import.meta.url);
entry.search = new URL(import.meta.url).search;
entry.searchParams.set("top", "1");
await import(entry.href);
