import {scenario, assert} from "../support.mjs";
import {open, api, click, settled} from "../fixtures/browser.mjs";
const stageWhite = "stagebox stage colour white";
const stageFull = "stagebox stage brightness full";
const hallFull = "stagebox hall brightness full";
const spooky = "stagebox hall mixer spooky random mixed fade fast";
const row = (w, zone) => w.page.locator(".stagebox-section").filter({has: w.page.getByRole("heading", {name: zone, exact: true})});
const starts = data => data.records.filter(r => r.id === "stagebox_qlc_ws_out" && /setFunctionStatus\|\d+\|1$/.test(r.msg.payload));
async function spookyPreference(w) {
  await click(w, "hall colour mixed"); await click(w, "Festive"); await click(w, "Back");
}
async function lit(w) {
  await open(w); await click(w, "stage brightness full on"); await click(w, "hall brightness hall full"); await spookyPreference(w);
}
scenario("lighting_zones_001", [
  w => open(w),
  async w => {
    const buttons = row(w,"Stage").getByRole("button");
    assert.deepEqual(await buttons.allTextContents(), ["Off", "Half on", "Full on"]);
    const tops = await buttons.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().top));
    assert.equal(new Set(tops).size, 1);
    assert.equal(await row(w,"Stage").getByRole("heading",{name:"Brightness",exact:true}).count(),1);
  },
  async w => {
    assert.equal(await row(w,"Stage").getByRole("heading",{name:"Colour",exact:true}).count(),0);
    assert.equal(await row(w,"Hall").getByRole("button",{name:"hall colour white",exact:true}).count(),1);
    assert.equal(await row(w,"Hall").getByRole("button",{name:"hall colour mixed",exact:true}).count(),1);
  },
]);
scenario("lighting_zones_002", [
  w => open(w), spookyPreference,
  async () => assert.equal(starts(await api({})).length,0),
  async w => {
    for(const name of ["hall colour mixed","hall brightness off"]) assert.equal(await w.page.getByRole("button",{name,exact:true}).getAttribute("aria-pressed"),"true");
    assert.equal(Object.keys((await api({})).running).length,0);
  },
  w => click(w,"hall brightness hall full"),
  async () => assert.deepEqual(Object.keys((await api({})).running).sort(), [hallFull,spooky].sort()),
]);
scenario("lighting_zones_003", [lit,
  w => click(w,"hall brightness off"),
  async () => assert.deepEqual(Object.keys((await api({})).running).sort(), [stageFull,stageWhite].sort()),
  w => click(w,"hall brightness hall full"),
  async () => assert.ok((await api({})).running[spooky]),
]);
scenario("lighting_zones_004", [lit,
  async w => {w.before = (await api({})).records.length; await click(w,"stage brightness half on");},
  async w => {
    const data=await api({}); const sent=data.records.slice(w.before).filter(r=>r.id==="stagebox_qlc_ws_out" && r.msg.payload.includes("setFunctionStatus")).map(r=>r.msg.payload);
    assert.deepEqual(sent,[`QLC+API|setFunctionStatus|${data.functions[stageFull]}|0`,`QLC+API|setFunctionStatus|${data.functions["stagebox stage brightness half"]}|1`]);
  },
  async () => {const data=await api({}); assert.ok(data.running[hallFull] && data.running[spooky]);},
]);
scenario("lighting_zones_005", [
  async w => {w.cfg.zones[0].colours.push({id:"mix",label:"Mixed",mixer:{}}); await open(w); await click(w,"stage brightness full on"); await click(w,"hall brightness hall full");},
  async w => {await click(w,"stage colour mixed"); await click(w,"RGB"); await click(w,"Back"); await spookyPreference(w);},
  async w => {
    const data=await api({}); assert.ok(data.running["stagebox stage mixer rgb random mixed fade fast"] && data.running[spooky]);
    await click(w,"stage colour mixed"); assert.equal(await w.page.getByRole("button",{name:"RGB",exact:true}).getAttribute("aria-pressed"),"true");
    await click(w,"Back"); await click(w,"hall colour mixed"); assert.equal(await w.page.getByRole("button",{name:"Festive",exact:true}).getAttribute("aria-pressed"),"true");
  },
]);
scenario("lighting_zones_006", [w=>open(w),
  async w=>{const data=await api({}); w.functions=data.functions; w.missing="stagebox hall mixer spooky sequence together snap slow"; delete data.functions[w.missing]; await api({globals:{qlcFunctionByName:data.functions}}); await settled(w);},
  async w=>{const response=await w.page.request.get(new URL("/stagebox/health",w.page.url()).href); assert.equal(response.status(),503); const report=await response.json(); const check=report.checks.find(c=>c.id==="cues"); assert.equal(check.ok,false); assert.match(check.detail,/spooky sequence together snap slow/);},
  async w=>{await click(w,"stage brightness full on"); assert.ok((await api({})).running[stageFull]); await click(w,"stage brightness off"); assert.ok(!(await api({})).running[stageFull]);},
  async w=>{w.functions[w.missing]=1000; await api({globals:{qlcFunctionByName:w.functions}}); await settled(w);},
  async w=>{const response=await w.page.request.get(new URL("/stagebox/health",w.page.url()).href); assert.ok((await response.json()).checks.find(c=>c.id==="cues").ok);},
]);
