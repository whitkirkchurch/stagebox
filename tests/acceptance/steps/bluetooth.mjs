import { scenario, assert } from '../support.mjs';
import { open, api, click, settled, pageIs } from '../fixtures/browser.mjs';
const setup = async (w, on = true) => {
  await open(w, 'Sound');
  await api({ bluetooth: { setup: true, on } });
  await settled(w);
};
const bt = async (body) => api({ bluetooth: body });
const waitPairing = (w) => w.page.getByRole('button', { name: 'Cancel', exact: true }).waitFor();
const pairing = async (w) => { await setup(w); await click(w, 'Connect device'); await waitPairing(w); };
const pair = async (w, on = true) => {
  await setup(w, on);
  await click(w, 'Connect device');
  await waitPairing(w);
  await bt({ authorize: true });
  const paired = await bt({ paired: true });
  assert.ok(paired.records.some(r => r.id === 'bluetooth-hardware' && r.msg.event === 'audio-authorized'));
  await settled(w);
  await w.page.getByRole('button', { name: 'Disconnect device', exact: true }).waitFor();
};
const checkPhone = async (surface) => {
  const text = await surface.innerText();
  assert.match(text, /Alice’s phone/);
  assert.doesNotMatch(text, /AA:00:00:00:00:01/);
};
const identified = (w) => checkPhone(w.page.locator('.stagebox-bluetooth'));
const ended = async (w) => {
  await settled(w);
  await w.page.getByRole('button', { name: 'Connect device', exact: true, disabled: false }).waitFor();
  assert.equal(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isEnabled(), true);
  assert.equal(await w.page.getByRole('button', { name: 'Cancel', exact: true }).count(), 0);
  const data = await bt({});
  assert.equal(data.bluetoothResult.bluetooth.device, null);
  assert.equal(data.bluetoothResult.bluetooth.pairing, false);
};
const hardware = (data, id) => data.records.filter(r => r.id === id).map(r => r.msg);
const requestOff = async (w, control) => {
  if (control === 'Home All off') {
    await click(w, 'Back');
    await pageIs(w, 'Home');
    await click(w, 'All off');
  } else await click(w, 'Turn power off');
};
const faded = async (w) => {
  const data = await bt({ fadeComplete: true });
  await settled(w);
  const output = hardware(data, 'audio-output');
  const start = output.find(m => m.event === 'fade-start').time;
  const gains = output.filter(m => m.gain !== undefined);
  assert.equal(gains.length, 10);
  assert.equal(gains.at(-1).gain, 0);
  assert.ok(gains.at(-1).time - start >= .49);
  assert.ok(gains.at(-1).time - start < 1.5);
  assert.ok(gains.every(m => m.sink === 'stagebox-limited'));
  const off = hardware(data, 'stagebox_power_mqtt').filter(m => m.topic === 'stagebox/power/speakers/set' && JSON.parse(m.payload).on === false);
  assert.ok(off.length);
  assert.ok(off.every(m => m.time >= gains.at(-1).time));
};
const disconnected = async () => {
  const data = await bt({ releaseStop: true });
  assert.deepEqual(data.bluetoothResult.devices, []);
  assert.equal(data.bluetoothResult.playing, false);
  assert.equal(data.bluetoothResult.bluetooth.device, null);
  assert.ok(data.bluetoothResult.remembered.includes('/org/bluez/hci0/dev_AA'));
  assert.equal(hardware(data, 'bluetooth-hardware').some(m => m.event === 'forget'), false);
};
scenario('bluetooth_001', [(w) => setup(w), async (w) => { await click(w, 'Connect device'); await waitPairing(w); }, async (w) => {
  const dialog = w.page.getByRole('dialog', { name: 'Pairing mode' });
  const text = await dialog.innerText();
  assert.match(text, /Bluetooth settings/);
  assert.deepEqual(await dialog.getByRole('button').allTextContents(), ['Cancel']);
  assert.ok(await dialog.evaluate(el => el.matches(':modal') && el.contains(document.activeElement)));
  assert.match(text, /Pairing mode/); assert.match(text, /Whitkirk Community Centre/); assert.match(text, /seconds remaining/);
  assert.ok(await w.page.getByRole('button', { name: 'Cancel', exact: true }).isVisible());
}, async (w) => assert.equal(await w.page.getByRole('button', { name: 'Connect device', exact: true, includeHidden: true }).isDisabled(), true)]);
const noPin = async (w) => {
  assert.equal(await w.page.getByLabel('Bluetooth PIN').count(), 0);
  assert.equal(await w.page.getByRole('button', { name: 'PIN matches', exact: true }).count(), 0);
  assert.equal(await w.page.getByRole('button', { name: 'Confirm device', exact: true }).count(), 0);
};
scenario('bluetooth_002', [async (w) => {
  await pairing(w); await bt({ authorize: true }); await settled(w);
}, async (w) => { await checkPhone(w.page.getByRole('dialog')); await noPin(w); }, async (w) => {
  await bt({ paired: true }); await settled(w);
}, identified, async (w) => {
  assert.ok(await w.page.getByRole('button', { name: 'Disconnect device', exact: true }).isEnabled());
  assert.equal(await w.page.getByRole('button', { name: 'Connect device', exact: true }).count(), 0);
  assert.equal(await w.page.getByRole('button', { name: 'Cancel', exact: true }).count(), 0);
  assert.equal(await w.page.getByRole('dialog').count(), 0);
  await noPin(w);
}]);
scenario('bluetooth_003', [(w) => setup(w), async (w) => {
  await click(w, 'Connect device'); await waitPairing(w); await bt({ agent: 'RequestPinCode' }); await settled(w);
}, async (w) => {
  assert.match(await w.page.locator('.stagebox-bluetooth').innerText(), /requires a PIN/);
  await noPin(w); await ended(w);
}]);
scenario('bluetooth_004', [(w) => setup(w), async (w, end) => {
  await click(w, 'Connect device');
  await waitPairing(w);
  if (end === 'the operator cancels') await click(w, 'Cancel');
  else await bt({ expire: true });
}, ended]);
scenario('bluetooth_005', [(w) => pair(w), () => bt({ second: true }), async (w) => {
  await identified(w);
  assert.ok(hardware(await bt({}), 'bluetooth-hardware').some(m => m.event === 'second-rejected'));
}, (w) => click(w, 'Disconnect device'), async (w) => {
  await ended(w);
  const data = await bt({});
  assert.ok(hardware(data, 'bluetooth-hardware').some(m => m.event === 'disconnect' && m.device.endsWith('dev_AA')));
  assert.deepEqual(data.bluetoothResult.remembered, ['/org/bluez/hci0/dev_AA']);
  assert.equal(hardware(data, 'bluetooth-hardware').some(m => m.event === 'forget'), false);
}]);
scenario('bluetooth_006', [(w) => pair(w), async (w) => { await bt({ drop: true }); await settled(w); }, async () => {
  const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, []);
  assert.deepEqual(data.bluetoothResult.remembered, ['/org/bluez/hci0/dev_AA']);
}, async (w) => { await bt({ reconnect: true }); await settled(w); }, identified]);
scenario('bluetooth_007', [(w) => setup(w), async (w) => {
  await click(w, 'Connect device'); await waitPairing(w); await bt({ agent: 'RequestConfirmation' }); await settled(w);
}, async (w) => {
  assert.ok(hardware(await bt({}), 'bluetooth-hardware').some(m => m.event === 'agent-reply' && m.accepted));
  await noPin(w);
}]);
scenario('bluetooth_008', [async (w) => {
  await pair(w, true); await bt({ extraDevice: true });
}, requestOff, faded, async () => {
  await disconnected();
  const events = hardware(await bt({}), 'bluetooth-hardware');
  assert.ok(events.some(m => m.event === 'stop-playback'));
  for (const [index, event] of events.entries()) {
    if (event.event === 'disconnect') {
      assert.ok(events.slice(0, index).some(m => m.event === 'stop-playback' && m.device === event.device));
    }
  }
}, async (w) => {
  const requests = () => hardware(w.shutdownData, 'stagebox_power_mqtt').filter(m => m.topic === 'stagebox/power/rack/set').map(m => JSON.parse(m.payload).on);
  w.shutdownData = await bt({});
  assert.ok(requests().length && requests().every(Boolean));
  w.shutdownData = await bt({ confirmSpeakersOff: true });
  assert.ok(requests().every(Boolean));
  await w.page.waitForTimeout(2100);
  w.shutdownData = await bt({ tick: true });
  assert.equal(requests().at(-1), false);
}]);
scenario('bluetooth_009', [async (w) => {
  await pair(w, true); await bt({ blockStop: true });
}, (w) => requestOff(w, 'Home All off'), faded, async () => {
  const data = await bt({});
  assert.ok(hardware(data, 'bluetooth-hardware').some(m => m.event === 'stop-playback'));
  assert.equal(hardware(data, 'bluetooth-hardware').some(m => m.event === 'disconnect'), false);
  assert.ok(hardware(data, 'stagebox_power_mqtt').some(m => m.topic.endsWith('/speakers/set') && !JSON.parse(m.payload).on));
}, () => bt({ releaseStop: true }), disconnected]);
scenario('bluetooth_010', [async (w) => {
  await setup(w, false); await bt({ mute: true });
}, async (w) => {
  await open(w, 'Maintenance'); await click(w, 'Both');
}, async () => {
  const data = await bt({});
  assert.ok(hardware(data, 'audio-output').some(m => m.gain === 1 && m.sink === 'stagebox-limited'));
  assert.ok(hardware(data, 'audio-test').some(m => m.event === 'playing' && m.sink === 'stagebox-limited'));
}, async () => assert.equal(hardware(await bt({}), 'stagebox_power_mqtt').length, 0)]);
scenario('bluetooth_011', [(w) => setup(w), async (w) => {
  await bt({ fail: true }); await click(w, 'Connect device');
}, async (w) => {
  await w.page.locator('.stagebox-bluetooth').getByText(/failed/i).waitFor();
  assert.match(await w.page.locator('.stagebox-bluetooth').innerText(), /failed/i);
  assert.ok(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isEnabled());
  await bt({ setup: true });
}]);
scenario('bluetooth_012', [(w) => setup(w, false), async (w) => {
  w.soundText = await w.page.locator('main').innerText();
  w.soundBack = await w.page.getByRole('button', { name: 'Back', exact: true }).boundingBox();
  await click(w, 'Back'); await click(w, 'Lights'); await pageIs(w, 'Lighting');
}, async (w) => {
  assert.match(w.soundText, /Turn power on/); assert.match(w.soundText, /Bluetooth/);
  assert.doesNotMatch(w.soundText, /Full on/);
  const text = await w.page.locator('main').innerText();
  assert.match(text, /Turn power off/); assert.match(text, /Full on/); assert.doesNotMatch(text, /Bluetooth/);
}, async (w) => {
  const back = await w.page.getByRole('button', { name: 'Back', exact: true }).boundingBox();
  const status = await w.page.locator('.stagebox-status-bar').boundingBox();
  assert.deepEqual(back, w.soundBack);
  assert.equal(back.y + back.height, status.y - 16);
}]);
scenario('bluetooth_013', [(w) => setup(w), async (w) => {
  await click(w, 'Connect device'); await waitPairing(w);
  await bt({ agent: 'RequestAuthorization', stale: true }); await settled(w);
}, async (w) => {
  const data = await bt({});
  assert.ok(hardware(data, 'bluetooth-hardware').some(m => m.event === 'agent-reply' && !m.accepted));
  assert.equal(data.bluetoothResult.bluetooth.pairing, true);
  assert.equal(data.bluetoothResult.bluetooth.candidate, null);
  await waitPairing(w);
}]);
scenario('bluetooth_014', [(w) => pair(w), async (w) => {
  w.route = await bt({ route: true });
}, (w) => {
  const command = hardware(w.route, 'audio-receiver').find(m => m.event === 'route');
  assert.ok(command.arguments.includes('--capture=bluez_input.AA_00_00_00_00_01.0'));
  assert.ok(command.arguments.includes('--playback=stagebox-limited'));
  assert.equal(command.runtime, '/run/test-audio');
}, (w) => {
  const command = hardware(w.route, 'audio-receiver').find(m => m.event === 'route');
  assert.ok(command.arguments.some(a => a.includes('node.dont-fallback=true')));
  assert.ok(command.arguments.some(a => a.includes('node.dont-reconnect=true')));
}]);
scenario('bluetooth_015', [(w) => setup(w), () => bt({ agent: 'RequestAuthorization' }), async (w) => {
  const data = await bt({});
  assert.ok(hardware(data, 'bluetooth-hardware').some(m => m.event === 'agent-reply' && !m.accepted));
  assert.equal(data.bluetoothResult.bluetooth.candidate, null);
  assert.equal(data.bluetoothResult.bluetooth.pairing, false);
  await noPin(w);
}]);
scenario('bluetooth_016', [(w) => pair(w), async (w) => {
  w.beforeRoute = await bt({}); w.route = await bt({ route: true });
}, (w) => {
  const processes = hardware(w.route, 'bluetooth-hardware').filter(m => m.event === 'audio-process').map(m => m.command);
  assert.deepEqual(processes, ['pw-dump', 'pw-loopback']);
}, (w) => {
  const writes = data => hardware(data, 'bluetooth-hardware').filter(m => ['trust', 'untrust', 'pairing'].includes(m.event));
  assert.deepEqual(writes(w.route), writes(w.beforeRoute));
}]);
const remembered = async (w) => { await pair(w); await bt({ rememberOther: true }); await settled(w); };
scenario('bluetooth_017', [remembered, async (w) => { await bt({ reconnect: true, other: true }); await settled(w); }, async (w) => {
  await identified(w); const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, ['/org/bluez/hci0/dev_AA']);
  assert.equal(data.bluetoothResult.remembered.length, 2);
}, async (w) => {
  await click(w, 'Disconnect device'); await bt({ reconnect: true, other: true }); await settled(w);
}, async (w) => {
  assert.match(await w.page.locator('.stagebox-bluetooth').innerText(), /Bob’s phone/);
  const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, ['/org/bluez/hci0/dev_BB']);
  assert.equal(data.bluetoothResult.remembered.length, 2);
}]);
scenario('bluetooth_018', [async (w) => pair(w, true), (w) => requestOff(w, 'Sound power off'), faded,
  () => bt({ reconnect: true }), async () => {
    const data = await bt({});
    assert.deepEqual(data.bluetoothResult.devices, []);
    assert.deepEqual(data.bluetoothResult.remembered, ['/org/bluez/hci0/dev_AA']);
  }]);
scenario('bluetooth_019', [remembered, async (w) => {
  await open(w, 'Maintenance'); await click(w, 'Forget all devices'); await settled(w);
}, async () => {
  const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, []);
  assert.deepEqual(data.bluetoothResult.remembered, []);
  assert.equal(data.bluetoothResult.bluetooth.device, null);
  const forgotten = hardware(data, 'bluetooth-hardware').filter(m => m.event === 'forget').map(m => m.device);
  assert.deepEqual(forgotten.sort(), ['/org/bluez/hci0/dev_AA', '/org/bluez/hci0/dev_BB']);
}, async (w) => {
  assert.match(await w.page.locator('main').innerText(), /Bluetooth/);
  assert.match(await w.page.locator('main').innerText(), /0 saved devices/);
  assert.match(await w.page.locator('main').innerText(), /All devices disconnected and forgotten/);
}]);
scenario('bluetooth_020', [remembered, async (w) => {
  const response = await w.page.request.post(new URL('/api/actions', w.page.url()).href, { data: { action: 'bluetoothForgetAll' } });
  w.forgetAccepted = (await response.json()).accepted;
}, async (w) => {
  assert.equal(w.forgetAccepted, false);
  assert.equal((await bt({})).bluetoothResult.remembered.length, 2);
  assert.equal(await w.page.getByRole('button', { name: 'Forget all devices', exact: true }).count(), 0);
}]);

scenario('bluetooth_021', [async (w, state) => {
  await setup(w);
  await bt({ rememberPhone: true });
  await bt(state === 'the output is not ready' ? { outputLost: true } : {
    powerState: { 'power is off': 'off', 'power is unreachable': 'unreachable', 'power is still starting': 'pending' }[state],
  });
  w.readinessState = state;
  await settled(w);
}, async (w) => {
  const response = await w.page.request.post(new URL('/api/actions', w.page.url()).href, { data: { action: 'bluetoothConnect' } });
  w.connectAccepted = (await response.json()).accepted;
  w.authorization = await bt({ agent: 'AuthorizeService' });
}, async (w) => {
  assert.equal(w.connectAccepted, false);
  assert.ok(await w.page.locator('button').filter({ hasText: /^Connect device$/ }).isDisabled());
  assert.match(await w.page.locator('.stagebox-bluetooth').innerText(), w.readinessState === 'the output is not ready' ? /output is not ready/ : /Turn sound power on.*ready/);
  if (w.readinessState === 'power is unreachable') {
    assert.ok(await w.page.getByRole('heading', { name: 'Sound unavailable', exact: true }).isVisible());
  }
}, async (w) => {
  assert.ok(hardware(w.authorization, 'bluetooth-hardware').some(m => m.event === 'agent-reply' && !m.accepted));
  assert.deepEqual(w.authorization.bluetoothResult.devices, []);
  assert.deepEqual(w.authorization.bluetoothResult.remembered, ['/org/bluez/hci0/dev_AA']);
}]);

scenario('bluetooth_022', [async (w) => {
  await setup(w, false);
  await bt({ rememberPhone: true, gainPending: true });
  assert.ok(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isDisabled());
}, async (w) => {
  await bt({ powerState: 'on' }); await settled(w);
}, async (w) => {
  assert.ok(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isDisabled());
  const data = await bt({ agent: 'AuthorizeService' });
  assert.ok(hardware(data, 'bluetooth-hardware').some(m => m.event === 'agent-reply' && !m.accepted));
}, async (w) => {
  await bt({ tick: true }); await settled(w);
}, async (w) => {
  assert.ok(hardware(await bt({}), 'audio-output').some(m => m.gain === 1));
  assert.ok(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isEnabled());
  await click(w, 'Connect device'); await waitPairing(w);
}]);

const soundBlind = async (w) => {
  await w.page.getByRole('heading', { name: 'Sound unavailable', exact: true }).waitFor();
  assert.deepEqual(await w.page.getByRole('button').allTextContents(), ['Back']);
};
const requestOutagePairing = async (w) => {
  const response = await w.page.request.post(new URL('/api/actions', w.page.url()).href, { data: { action: 'bluetoothConnect' } });
  assert.equal((await response.json()).accepted, false);
  for (const agent of ['RequestConfirmation', 'AuthorizeService']) {
    const data = await bt({ other: true, agent });
    assert.equal(hardware(data, 'bluetooth-hardware').filter(m => m.event === 'agent-reply').at(-1).accepted, false);
  }
};
const noOutagePowerCommands = (w, data) => {
  assert.deepEqual(data.records.slice(w.outageRecords).filter(r => r.id === 'stagebox_power_mqtt' && /\/(rack|speakers)\/set$/.test(r.msg.topic)), []);
};

scenario('bluetooth_023', [async (w) => {
  await pair(w);
  w.outageRecords = (await bt({})).records.length;
  await bt({ powerOffline: 'speakers', tick: true, refresh: true }); await settled(w);
}, soundBlind, async () => {
  const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, ['/org/bluez/hci0/dev_AA']);
  assert.deepEqual(data.bluetoothResult.remembered, ['/org/bluez/hci0/dev_AA']);
  assert.equal(data.bluetoothResult.playing, true);
}, requestOutagePairing, async (w) => {
  const data = await bt({});
  assert.deepEqual(data.bluetoothResult.devices, ['/org/bluez/hci0/dev_AA']);
  assert.deepEqual(data.records.slice(w.outageRecords).filter(r => r.id === 'bluetooth-hardware' && r.msg.event === 'disconnect'), []);
  noOutagePowerCommands(w, data);
}, async (w) => {
  await open(w, 'Maintenance'); await click(w, 'Forget all devices'); await settled(w);
}, async () => {
  assert.deepEqual((await bt({})).bluetoothResult.remembered, []);
}]);

scenario('bluetooth_024', [async (w) => {
  await pairing(w);
  w.outageRecords = (await bt({})).records.length;
  await bt({ powerOffline: 'speakers', tick: true }); await settled(w);
}, requestOutagePairing, async (w) => {
  await soundBlind(w);
  const data = await bt({});
  assert.equal(data.bluetoothResult.bluetooth.pairing, true);
  assert.deepEqual(data.bluetoothResult.devices, []);
  noOutagePowerCommands(w, data);
}, async (w) => {
  await bt({ expire: true }); await settled(w);
}, async (w) => {
  assert.equal((await bt({})).bluetoothResult.bluetooth.pairing, false);
  await requestOutagePairing(w);
  await soundBlind(w);
}, async (w) => {
  await bt({ powerReport: { device: 'speakers', actual: true }, tick: true }); await settled(w);
}, async (w) => {
  await soundBlind(w);
  await requestOutagePairing(w);
  let commands = hardware(await bt({}), 'stagebox_power_mqtt').filter(m => m.topic.endsWith('/set'));
  assert.ok(commands.some(m => m.topic.endsWith('/speakers/set') && JSON.parse(m.payload).on === false));
  assert.ok(commands.filter(m => m.topic.endsWith('/rack/set')).every(m => JSON.parse(m.payload).on === true));
  await bt({ powerReport: { device: 'speakers', actual: false }, tick: true });
  await new Promise(resolve => setTimeout(resolve, 2100));
  await bt({ tick: true });
  commands = hardware(await bt({}), 'stagebox_power_mqtt').filter(m => m.topic.endsWith('/set'));
  assert.ok(commands.some(m => m.topic.endsWith('/rack/set') && JSON.parse(m.payload).on === false));
  await bt({ powerReport: { device: 'rack', actual: false }, tick: true, refresh: true }); await settled(w);
  assert.equal(await w.page.locator('.stagebox-service-blind').count(), 0);
  assert.ok(await w.page.getByRole('button', { name: 'Turn power on', exact: true }).isEnabled());
  assert.ok(await w.page.getByRole('button', { name: 'Connect device', exact: true }).isDisabled());
  const data = await bt({});
  assert.equal(data.bluetoothResult.bluetooth.pairing, false);
  assert.deepEqual(data.bluetoothResult.devices, []);
}]);
