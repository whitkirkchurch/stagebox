module.exports = {
  default: {
    parallel: 2,
    paths: ["../../specs/features/*.feature"],
    import: ["support.mjs", "steps/*.mjs"],
    format: ["progress", "json:results.json"],
    formatOptions: { snippetInterface: "async-await" },
  },
};
