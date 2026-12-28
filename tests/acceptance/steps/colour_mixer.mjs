import { scenario, assert } from "../support.mjs";
import { open, api, click, settled, pageIs } from "../fixtures/browser.mjs";

const defaults = ["Rainbow", "Random", "Mixed", "Fade", "Fast"];
const labels = { Mixed: "Individual", Spooky: "Festive" };
const groups = ["Palette", "Order", "Layout", "Transition", "Speed"];
const preset = (values) =>
  `stagebox hall mixer ${values.join(" ").toLowerCase()}`;
const row = (w, group) =>
  w.page.locator(".stagebox-section").filter({
    has: w.page.getByRole("heading", { name: group, exact: true }),
  });
const hardware = (data) =>
  data.records.filter(
    (r) =>
      r.id === "stagebox_qlc_ws_out" &&
      r.msg.payload.includes("setFunctionStatus"),
  );
async function prepare(w) {
  await open(w, "Lighting");
  await click(w, "hall brightness hall full");
}
async function opened(w) {
  await prepare(w);
  await click(w, "hall colour mixed");
  await pageIs(w, "Colour mixer");
}
async function highlighted(w, values = defaults) {
  assert.equal(
    await w.page.locator(".stagebox-mixer .stagebox-section").count(),
    5,
  );
  for (const [i, group] of groups.entries()) {
    const selected = row(w, group).locator('[aria-pressed="true"]');
    assert.equal(await selected.count(), 1);
    assert.equal(
      await selected.innerText(),
      labels[values[i]] ?? values[i],
    );
    const buttons = row(w, group).getByRole("button");
    assert.equal(await buttons.count(), group === "Palette" ? 3 : 2);
    const bounds = await buttons.evaluateAll((elements) =>
      elements.map((el) => el.getBoundingClientRect().top),
    );
    assert.equal(new Set(bounds).size, 1, `${group} options share a row`);
  }
}
async function active(w, cue) {
  const data = await api({});
  assert.ok(data.running[cue]);
  for (const [name, running] of Object.entries(data.running))
    if (
      name.startsWith("stagebox hall mixer ") ||
      name === "stagebox hall colour white"
    )
      assert.equal(running, name === cue);
  return data;
}

scenario("colour_mixer_001", [
  async (w) => {
    await prepare(w);
    await click(w, "stage brightness full on");
    await click(w, "hall colour white");
  },
  (w) => click(w, "hall colour mixed"),
  async (w) => {
    await pageIs(w, "Colour mixer");
    await highlighted(w);
  },
  async (w) => {
    const data = await active(w, preset(defaults));
    assert.ok(data.running["stagebox stage brightness full"]);
  },
  (w) => click(w, "Back"),
  async (w) => {
    await pageIs(w, "Lighting");
    assert.equal(
      await w.page
        .getByRole("button", { name: "hall colour mixed", exact: true })
        .getAttribute("aria-pressed"),
      "true",
    );
    assert.equal(
      await w.page
        .getByRole("button", { name: "hall colour white", exact: true })
        .getAttribute("aria-pressed"),
      "false",
    );
  },
  async (w) => {
    const before = hardware(await api({})).length;
    await click(w, "hall colour mixed");
    assert.equal(hardware(await api({})).length, before);
    await highlighted(w);
  },
]);
scenario("colour_mixer_002", [
  opened,
  async (w, option, group) => {
    w.values = [...defaults];
    w.values[groups.indexOf(group)] = option;
    await row(w, group)
      .getByRole("button", { name: labels[option] ?? option, exact: true })
      .click();
    await settled(w);
  },
  async (w) => {
    await active(w, preset(w.values));
    await highlighted(w, w.values);
  },
  async (w) => {
    await click(w, "Back");
    await click(w, "hall colour white");
    await active(w, "stagebox hall colour white");
  },
]);
scenario("colour_mixer_003", [
  async (w) => {
    await opened(w);
    const data = await api({});
    delete data.functions["stagebox hall mixer rgb random mixed fade fast"];
    await api({ globals: { qlcFunctionByName: data.functions } });
    await settled(w);
    w.beforeHardware = hardware(await api({})).length;
  },
  async (w) => {
    const rgb = row(w, "Palette").getByRole("button", {
      name: "RGB",
      exact: true,
    });
    assert.ok(await rgb.isDisabled());
    const reason = await rgb.evaluate(
      (el) =>
        document.getElementById(el.getAttribute("aria-describedby"))
          ?.textContent,
    );
    assert.match(reason, /unavailable/i);
  },
  async (w) => {
    w.rejected = await w.page.request.post(
      new URL("/api/actions", w.page.url()).href,
      {
        data: {
          action: "setMixerOption",
          scene: "hall-mix",
          field: "palette",
          value: "rgb",
        },
      },
    );
  },
  async (w) => {
    assert.equal((await w.rejected.json()).accepted, false);
    assert.equal(
      hardware(await active(w, preset(defaults))).length,
      w.beforeHardware,
    );
    await highlighted(w);
    await click(w, "Back");
    await pageIs(w, "Lighting");
    assert.equal(await w.page.locator(".stagebox-service-blind").count(), 0);
    await click(w, "hall colour white");
    await active(w, "stagebox hall colour white");
    await click(w, "stage brightness full on");
    assert.ok((await api({})).running["stagebox stage brightness full"]);
    await click(w, "hall brightness off");
    assert.ok(!(await api({})).running["stagebox hall colour white"]);
    await click(w, "hall colour mixed");
    await highlighted(w);
  },
]);
scenario("colour_mixer_004", [
  async (w) => {
    await opened(w);
    await click(w, "RGB");
    await active(w, "stagebox hall mixer rgb random mixed fade fast");
  },
  async (w) => {
    await click(w, "Back");
    await click(w, "Turn power off");
    let data = await api({});
    const state = {
      ...data.power.lighting,
      actual: false,
      desired: false,
      interlock: false,
      pending: false,
      barrier: null,
    };
    await api({ globals: { stageboxPower: { lighting: state } } });
    await settled(w);
    await click(w, "Turn power on");
    data = await api({});
    await api({
      globals: {
        stageboxPower: {
          lighting: {
            ...data.power.lighting,
            actual: true,
            desired: true,
            pending: false,
          },
        },
      },
    });
    await settled(w);
  },
  async (w) => {
    await click(w, "hall brightness hall full");
    await click(w, "hall colour mixed");
    await highlighted(w);
    await active(w, preset(defaults));
  },
]);
