// Shared documentation/a11y scene setup through production action boundaries.
export async function configureLightingScene(api, scene) {
  if (scene.actions)
    await api({
      messages: scene.actions.map((intent) => ({
        id: "stagebox_lighting_action_fn",
        msg: { payload: intent },
      })),
    });
  if (scene.missingScene) {
    const data = await api({});
    delete data.functions[scene.missingScene.toLowerCase()];
    await api({ globals: { qlcFunctionByName: data.functions } });
  }
}
