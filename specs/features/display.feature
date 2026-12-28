# Evidence: Display flow; docs/display-and-kiosk.md
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Blanking and deliberate display wake
  The first wake touch must never operate a lighting control.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @display_001
  Scenario: Blanking shows the wake shield
    Given wake shielding is enabled
    When display blanking is requested
    Then the black wake shield covers the dashboard

  @baseline @display_002
  Scenario: Resuming removes the shield
    Given the wake shield is visible
    When display resume is requested
    Then the shield is hidden and Home is selected

  @baseline @display_003
  Scenario: The first wake touch cannot select a scene
    Given the shield covers the display over a scene button
    When I touch that position
    Then the shield is dismissed and Home is selected
    And that touch does not select a sub-page or cause a lighting or supply action

  @baseline @display_004
  Scenario: The shield covers maintenance access
    Given the wake shield is visible
    When I touch the status-bar position
    Then the shield receives that touch
    And maintenance PIN entry does not open

  @baseline @display_005
  Scenario: Blank after the idle interval
    Given dashboard mode is active and blanking is enabled
    When the configured idle interval passes without input
    Then display blanking occurs

  @baseline @display_006
  Scenario: Disable the wake shield independently
    Given wake shielding is disabled
    When the display blanks
    Then no dashboard wake shield is shown

  @baseline @display_007
  Scenario: Blank without switching panel power off
    Given panel power-off is disabled and wake shielding is enabled
    When the display blanks
    Then the wake shield is shown and panel power remains on

  @baseline @display_008
  Scenario: Desktop mode pauses blanking
    Given dashboard mode is active
    When screen mode changes to desktop
    Then the kiosk closes and idle blanking pauses

  @baseline @display_009
  Scenario: Dashboard mode resumes blanking
    Given desktop mode is active with blanking paused
    When screen mode changes to dashboard
    Then the kiosk opens and idle blanking resumes

  @baseline @display_010
  Scenario: Restore broken blanking while the dashboard is healthy
    Given dashboard mode is active and the panel is healthy
    And idle blanking has stopped unexpectedly
    When the configured recovery interval passes
    Then idle blanking is restored

  @baseline @display_011
  Scenario: Blanking recovery does not wake an idle panel
    Given dashboard mode is active and the panel is already blanked
    When blanking health is checked
    Then the panel is not woken merely by that check

  @baseline @display_012
  Scenario: Blanking recovery respects desktop mode
    Given desktop mode is active
    When blanking health is checked
    Then blanking remains paused

  @display_013
  Scenario Outline: One completed wake touch restores the dashboard regardless of panel wake timing
    Given the display is blanked with the shield over a scene button
    When the first wake touch completes <timing> the panel wakes
    Then panel power is restored and Home remains selected
    And that touch does not select a sub-page or cause a lighting or supply action

    Examples:
      | timing |
      | before |
      | after  |
