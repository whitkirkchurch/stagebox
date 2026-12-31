@acceptance
Feature: Touchscreen Bluetooth audio receiver
  The Pi itself is an A2DP audio sink using its built-in Bluetooth radio.
  Bluetooth audio uses the same private, limited output as the admin stereo test.
  Pairing requires no PIN and automatically accepts the first phone in an operator-opened window.
  Saved phones are remembered; only one phone may be connected at a time.
  New connections require confirmed sound power and an audio output ready to play.

  @bluetooth_001
  Scenario: Open pairing from Sound with clear touchscreen feedback
    Given Sound has a configured Pi Bluetooth receiver
    When I tap Connect device
    Then a pairing dialog names Whitkirk Community Centre with instructions, a countdown and only Cancel
    And Connect device is disabled until pairing finishes

  @bluetooth_002
  Scenario: Automatically pair the first phone without a PIN or success modal
    Given a phone requests pairing in an open window
    Then the phone name appears without an address, a PIN keypad or confirmation button
    When the phone completes pairing without touchscreen confirmation
    Then the connected phone is identified by name without its address
    And Connect device becomes Disconnect device and pairing mode closes without a modal

  @bluetooth_003
  Scenario: PIN-only legacy devices fail clearly instead of opening a PIN dialog
    Given Sound has a configured Pi Bluetooth receiver
    When a device requires a legacy PIN during pairing
    Then a clear unsupported-PIN message is shown and a new pairing attempt is available

  @bluetooth_004
  Scenario Outline: Pairing can be cancelled or expire
    Given Sound has a configured Pi Bluetooth receiver
    When pairing is opened and <end>
    Then pairing ends without a connected device and Connect device is available

    Examples:
      | end                   |
      | the operator cancels  |
      | the countdown expires |

  @bluetooth_005
  Scenario: An active phone cannot be displaced by a new phone
    Given a phone is connected to the Pi
    When another phone attempts to pair
    Then the second phone is rejected and the active phone remains identified
    When I tap Disconnect device
    Then the phone is disconnected and remembered before Connect device is available

  @bluetooth_006
  Scenario: A disconnected phone is remembered and can reconnect without pairing again
    Given a phone is connected to the Pi
    When the phone loses its connection
    Then the receiver has no active phone and still remembers its bond
    When that saved phone reconnects while the receiver is free
    Then the connected phone is identified by name without its address

  @bluetooth_007
  Scenario: BlueZ confirmation is handled automatically during the pairing window
    Given Sound has a configured Pi Bluetooth receiver
    When BlueZ requests confirmation during an open pairing window
    Then the request succeeds without touchscreen PIN confirmation

  @bluetooth_008
  Scenario Outline: Both sound shutdown controls fade before power-off and phone cleanup
    Given a paired phone is playing through the limited output and sound power is on
    When I request shutdown using <control>
    Then the shared output fades to zero over half a second before any audio power-off command
    And phone playback is stopped and all devices are disconnected while saved bonds are retained
    And speakers are requested off while the rack stays on until speaker confirmation and the existing two-second delay

    Examples:
      | control           |
      | Sound power off   |
      | Home All off      |

  @bluetooth_009
  Scenario: An unresponsive phone cannot delay power-off after the fade
    Given a paired phone is playing and its playback control is unresponsive
    When I select Home All off while the phone is unresponsive
    Then the shared output fades to zero over half a second before any audio power-off command
    And audio power-off proceeds while the phone cleanup is still pending
    When the phone finally responds
    Then all devices are disconnected while saved bonds are retained

  @bluetooth_010
  Scenario: Admin stereo testing is independent of managed sound power
    Given the managed sound outputs are off and the shared output was faded
    When an authorized operator starts the admin stereo test
    Then the test is accepted and output gain is restored on the same limited sink
    And no managed power-on command is sent

  @bluetooth_011
  Scenario: Bluetooth failures have visible feedback
    Given Sound has a configured Pi Bluetooth receiver
    When the Pi Bluetooth radio cannot enter pairing mode
    Then an action failure is shown and the operator can try again

  @bluetooth_012
  Scenario: Sound and Lights contain their own controls with Back at the bottom
    Given sound and lighting power controls are configured
    When I open Sound and Lights in turn
    Then Sound shows sound power and Bluetooth while Lights shows lighting power and scenes
    And each page has Back at the bottom

  @bluetooth_013
  Scenario: A delayed request from a cancelled window cannot pair in its replacement window
    Given Sound has a configured Pi Bluetooth receiver
    When an old BlueZ authorization arrives after its window was cancelled and reopened
    Then the old request is rejected and the replacement pairing window remains open

  @bluetooth_014
  Scenario: Incoming Bluetooth audio uses the stereo test output path
    Given a phone is connected to the Pi
    When its Bluetooth audio stream appears
    Then the Pi routes only that phone's stream to the same private limited sink as the stereo test
    And no desktop or default output fallback is allowed

  @bluetooth_015
  Scenario: A new phone cannot pair outside the touchscreen pairing window
    Given Sound has a configured Pi Bluetooth receiver
    When a new phone asks BlueZ to pair without an open window
    Then pairing is rejected without reserving a phone or opening a PIN dialog

  @bluetooth_016
  Scenario: Stable playback uses persistent native audio processes
    Given a phone is connected to the Pi
    When its Bluetooth audio stream is checked one hundred and twenty times
    Then one persistent graph monitor and one native audio loopback are started
    And unchanged polling does not rewrite Bluetooth trust or pairability

  @bluetooth_017
  Scenario: Remembered phones cannot take over an active connection
    Given one phone is connected and another phone is remembered
    When the other remembered phone tries to connect
    Then the active phone remains connected and both saved bonds remain
    When the active phone is disconnected and the other remembered phone reconnects
    Then the other remembered phone is the only active connection

  @bluetooth_018
  Scenario: Sound power-off blocks automatic reconnection until audio is enabled
    Given a paired phone is playing through the limited output and sound power is on
    When I turn off Sound before attempting reconnection
    Then the shared output fades to zero over half a second before any audio power-off command
    When the remembered phone tries to reconnect while audio is muted
    Then it remains disconnected and its saved bond is retained

  @bluetooth_019
  Scenario: Maintenance can forget all saved Bluetooth devices
    Given one phone is connected and another phone is remembered
    When an authorized operator selects Forget all devices in Maintenance
    Then all devices are disconnected and every saved bond is deleted
    And the Maintenance Bluetooth section shows zero saved devices

  @bluetooth_020
  Scenario: Forget all devices requires authorized Maintenance access
    Given one phone is connected and another phone is remembered
    When Forget all devices is requested from the public Sound page
    Then the request is rejected and both saved bonds remain

  @bluetooth_021
  Scenario Outline: New connections wait for sound power and output readiness
    Given a saved phone is disconnected and <state>
    When Connect device and a remembered phone's audio authorization are requested
    Then Connect device is disabled with a clear sound readiness message
    And automatic reconnection is rejected without deleting the saved bond

    Examples:
      | state                    |
      | power is off             |
      | power is unreachable     |
      | power is still starting  |
      | the output is not ready  |

  @bluetooth_022
  Scenario: Startup recovers retained mute before admitting Bluetooth connections
    Given Sound starts with a saved phone and a retained muted output
    When sound power becomes confirmed on
    Then new Bluetooth connections remain blocked until output recovery completes
    When the audio service restores the limited output's gain
    Then the output has unity gain and Connect device becomes available

  @bluetooth_023
  Scenario: Sound outages preserve the connected phone while blocking new pairing
    Given a phone is connected when sound power becomes unreachable
    When I view the unavailable Sound page
    Then only Back is available and the connected phone and saved bond are retained
    When another phone tries to pair during the outage
    Then pairing is rejected without cycling power or disconnecting the current phone
    When an authorized operator uses Forget all devices during the outage
    Then the saved Bluetooth bonds are removed

  @bluetooth_024
  Scenario: Sound outages block new pairing while the existing window expires normally
    Given a pairing window is open when sound power becomes unreachable
    When another phone tries to pair during the outage
    Then Sound offers only Back and rejects pairing without closing the existing window or cycling power
    When the existing pairing window expires during the outage
    Then pairing closes and new connections remain blocked
    When sound power becomes reachable again
    Then Sound offers Turn power on after ordered recovery and keeps new connections blocked
