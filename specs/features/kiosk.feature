# Evidence: docs/display-and-kiosk.md
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Startup shielding and kiosk recovery
  A guard shields the desktop while the dashboard window is unavailable.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @kiosk_001
  Scenario: Shield the desktop during initial startup
    Given startup shielding is enabled and the panel has never been healthy
    When the desktop session starts
    Then a full-screen guard shows the configured starting message
    And touches cannot reach desktop controls

  @baseline @kiosk_002
  Scenario: Application readiness alone does not remove the guard
    Given the guard is visible
    And the dashboard service responds
    But its browser window is not running
    When panel health is checked
    Then the guard remains visible

  @baseline @kiosk_003
  Scenario: Hide the guard after stable panel health
    Given the guard is visible
    When the kiosk and browser remain healthy for the configured hide delay
    Then the guard is hidden

  @baseline @kiosk_004
  Scenario: Show recovery after a kiosk crash
    Given dashboard mode is active and the panel has previously been healthy
    When the browser exits unexpectedly
    Then the guard shows the configured recovering message

  @baseline @kiosk_005
  Scenario: Show unavailability after extended recovery
    Given the guard is showing recovery
    When the configured failure grace expires without a healthy panel
    Then it shows the configured unavailable message

  @baseline @kiosk_006
  Scenario: Recovery clears the guard after the hide delay
    Given the recovering guard is visible
    When the panel becomes healthy for the configured hide delay
    Then the guard is hidden

  @baseline @kiosk_007
  Scenario: Desktop mode does not summon the recovery guard
    Given desktop mode is active
    When kiosk exit is handled
    Then the guard is not started

  @baseline @kiosk_008
  Scenario: Controller loss is handled inside a healthy dashboard
    Given the kiosk and browser are healthy
    When controller contact is lost
    Then the desktop guard is not started for that loss
    And the dashboard handles lighting availability

  @baseline @kiosk_009
  Scenario: Returning from desktop retains healthy history
    Given the panel has previously been healthy
    When screen mode returns from desktop to dashboard
    Then it is not treated as an initial boot

  @baseline @kiosk_010
  Scenario: Wait for the dashboard before opening the kiosk
    Given the dashboard service is not yet available
    When the kiosk starts
    Then its browser waits for dashboard availability
