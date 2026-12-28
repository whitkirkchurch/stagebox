@acceptance
Feature: Sequenced audio power
  Audio power uses one control and waits for confirmed outputs between stages.

  Background:
    Given audio has a rack followed by speakers with a two-second separation

  @audio_power_001
  Scenario: One audio toggle shares the lighting power language
    When the power controls are displayed
    Then there is one Audio toggle and no individual rack or speaker toggle
    And audio power does not gate lighting controls

  @audio_power_002
  Scenario: Rack confirmation starts the power-on delay
    When I request audio power on
    Then the rack is requested on while speakers remain off
    And Audio shows Powering on and cannot be pressed again
    When the rack confirms on and less than two seconds pass
    Then speakers are still only requested off
    When two seconds have elapsed since rack confirmation
    Then speakers are requested on
    When speakers confirm on
    Then Audio offers Turn power off

  @audio_power_003
  Scenario: Speaker confirmation starts the power-off delay
    Given audio is fully powered on
    When I request audio power off
    Then speakers are requested off while the rack stays on
    And Audio shows Powering off and cannot be pressed again
    When speakers confirm off and less than two seconds pass
    Then the rack is still only requested on
    When two seconds have elapsed since speaker confirmation
    Then the rack is requested off
    When the rack confirms off
    Then Audio offers Turn power on

  @audio_power_004
  Scenario: Heartbeats cannot bypass missing rack confirmation
    When I request audio power on
    And a heartbeat is due without rack confirmation
    Then speakers are still only requested off

  @audio_power_005
  Scenario: Individual member intents cannot bypass the audio sequence
    When individual power toggles and publishes target the rack and speakers
    Then no individual power command is sent

  @audio_power_006
  Scenario: Lost communication cancels power-on
    When I request audio power on and the rack confirms on
    And contact with speakers is lost during the delay
    Then Audio is Unreachable and disabled
    And no grouped on command renews the watchdogs
    When fresh speaker contact returns
    Then recovery requests speakers off before cutting the rack
    When ordered recovery shutdown completes
    Then Audio offers Turn power on and does not resume the cancelled request

  @audio_power_007
  Scenario: Reconnected devices invalidate confirmation delays
    When I request audio power on and the rack confirms on
    And the rack reconnects during the delay
    Then the power-on request is cancelled
    And speakers are only requested off

  @audio_power_008
  Scenario: An unconfirmed switch times out
    When I request audio power on
    And thirty seconds pass without rack confirmation
    Then the power-on request is cancelled
    And the health endpoint explains the confirmation timeout

  @audio_power_009
  Scenario: Restarted application performs ordered shutdown
    Given audio is fully powered on
    When the application restarts with fresh output reports
    Then recovery requests speakers off before cutting the rack
    When ordered recovery shutdown completes
    Then Audio offers Turn power on and does not resume the cancelled request

  @audio_power_010
  Scenario: Old queued power commands cannot survive cancellation
    When I request audio power on
    And shared communication fails before the queued on command is published
    Then the obsolete on command is rejected by the transport

  @audio_power_011
  Scenario: Independent watchdogs favour speakers off first
    Given rack and speakers receive their final heartbeat together
    When their normal watchdog deadline expires
    Then speakers are off and the rack is still on
    When another two seconds pass
    Then the rack is off too

  @audio_power_012
  Scenario: Wall clock changes cannot shorten the separation
    When I request audio power on and the rack confirms on
    And the wall clock jumps forward by an hour
    Then speakers are still only requested off
    When two monotonic seconds pass
    Then speakers are requested on

  @audio_power_013
  Scenario: A lost prerequisite cancels the later stage
    When audio is waiting for speakers to confirm on
    And the rack unexpectedly confirms off
    Then the power-on request is cancelled
    And speakers are only requested off

  @audio_power_014
  Scenario: Heartbeats cannot bypass missing speaker-off confirmation
    Given audio is fully powered on
    When I request audio power off
    And a heartbeat is due without speaker confirmation
    Then the rack is still only requested on

  @audio_power_015
  Scenario: A fresh off confirmation is required after cancelling an on request
    When audio is waiting for speakers to confirm on
    And shared communication fails before any newer speaker report
    When fresh reports still show rack on and speakers off
    Then recovery requests speakers off before cutting the rack
    And the rack remains on until a newer speaker-off confirmation

  @audio_power_016
  Scenario: An outage during shutdown restarts ordered recovery
    Given audio is fully powered on
    When speakers have confirmed off and the rack is being requested off
    And shared communication fails during rack shutdown
    When fresh reports still show rack on and speakers off
    Then recovery requests speakers off before cutting the rack
    When ordered recovery shutdown completes
    Then Audio offers Turn power on and does not resume the cancelled request

  @audio_power_017
  Scenario: Repeated clicks cannot reverse a transition
    When I request audio power on
    And I submit another audio toggle while it is powering on
    Then the audio request remains on and speakers are still requested off
