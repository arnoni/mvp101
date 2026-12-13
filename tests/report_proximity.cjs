const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync("public/static/app.js", "utf8");
const toggle = { checked: false };
const watches = [];
const cleared = [];
let timeout;
const context = vm.createContext({
  $: () => toggle,
  window: { setTimeout(fn) { timeout = fn; }, clearTimeout() {} },
  navigator: { geolocation: {
    watchPosition(success, error, options) {
      assert.equal(options.maximumAge, 0);
      return watches.push({ success, error });
    },
    clearWatch(id) { cleared.push(id); }
  } }
});
vm.runInContext(source.slice(source.indexOf("let reportFix"), source.indexOf("function prefillReportLocation")), context);
function change(checked) {
  toggle.checked = checked;
  context.requestReportFix({ target: toggle });
}
const fix = { coords: { latitude: 16.05, longitude: 108.2 } };
const check = meters => context.reportProximity({ lat: 16.05 + meters / 6371000 * 180 / Math.PI, lng: 108.2 });
change(false);
assert.equal(watches.length, 0);
change(true);
watches[0].success(fix);
assert.equal(check(99.99), true);
assert.equal(check(100), true);
assert.equal(check(100.01), false);
change(false);
assert.equal(check(0), null);
change(true);
context.clearReportFix();
change(true);
watches[1].success(fix);
assert.equal(check(0), null);
watches[2].error();
assert.equal(check(0), null);
change(true);
timeout();
assert.equal(check(0), null);
assert.deepEqual(cleared, [1, 2, 3, 4]);
