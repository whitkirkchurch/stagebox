# Evidence: pin_verify.js; status_bar_admin.js; maintenance_info.js; starter-flows.json
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Maintenance access and confirmed restart
  Maintenance uses a deliberate hold, PIN entry and explicit restart confirmation.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @maintenance_001
  Scenario: A full status-bar hold opens PIN entry
    Given PIN entry is closed
    When I continuously hold the status bar for five seconds
    Then PIN entry opens empty
    And further holds cannot open another PIN entry while it remains open

  @baseline @maintenance_002
  Scenario Outline: An interrupted hold does not open maintenance
    Given PIN entry is closed
    When I hold the status bar for less than five seconds and <interruption>
    Then PIN entry does not open

    Examples:
      | interruption        |
      | release the pointer |
      | leave the bar       |
      | cancel the pointer  |

  @baseline @maintenance_003
  Scenario: Repeated open gestures do not duplicate the dialog
    Given PIN entry is open
    When another maintenance-open gesture occurs
    Then only the existing PIN dialog remains

  @baseline @maintenance_004
  Scenario: Suppress rapid reopening
    Given a maintenance-open gesture was accepted and its dialog has since closed
    When another open gesture occurs less than 1.5 seconds after the first
    Then PIN entry is not reopened

  @baseline @maintenance_005
  Scenario: Mask entered digits
    Given PIN entry is open
    When I enter four digits
    Then four masking dots are displayed rather than the digits

  @baseline @maintenance_006
  Scenario: Limit entry to eight digits
    Given eight digits have been entered
    When I press another digit
    Then the entered PIN remains eight digits

  @baseline @maintenance_007
  Scenario: Clear PIN entry
    Given digits have been entered
    When I select Clear
    Then entry is empty and reads "Enter PIN"

  @baseline @maintenance_008
  Scenario: Empty submission does not unlock
    Given PIN entry is empty
    When I select OK
    Then Maintenance is not opened
    And PIN entry remains open

  @baseline @maintenance_009
  Scenario: Correct PIN opens maintenance
    Given a maintenance PIN is configured
    When I submit the matching PIN
    Then Maintenance is selected and PIN entry is hidden
    And the entered PIN is cleared
    And status-bar holds are enabled again

  @baseline @maintenance_010
  Scenario: Wrong PIN returns to Home
    Given a maintenance PIN is configured
    When I submit an incorrect nonempty PIN
    Then Home is selected and PIN entry is hidden
    And Maintenance is not opened
    And the entered PIN is cleared and holds are enabled again

  @baseline @maintenance_011
  Scenario: An unset PIN cannot unlock
    Given no maintenance PIN is configured
    When a nonempty PIN is submitted
    Then Maintenance is not opened
    And a missing-PIN diagnostic is reported

  @baseline @maintenance_012
  Scenario: Cancel PIN entry
    Given PIN entry contains digits
    When I select Cancel
    Then Home is selected and PIN entry is hidden
    And the entered PIN is cleared and holds are enabled again

  @baseline @maintenance_013
  Scenario: PIN comparison trims surrounding whitespace
    Given the configured maintenance PIN has surrounding whitespace
    When the same digits are submitted with surrounding whitespace
    Then Maintenance is opened

  @baseline @maintenance_014
  Scenario: Show uptime and IP address
    Given current host information is available
    When Maintenance refreshes its information
    Then the supplied uptime and IP address are displayed

  @baseline @maintenance_015
  Scenario: Unreadable host information has fallback text
    Given host information cannot be interpreted
    When Maintenance displays it
    Then uptime and IP address are both "unknown"

  @baseline @maintenance_016
  Scenario: Missing host values have fallback text
    Given host information has no uptime or IP address
    When Maintenance displays it
    Then each missing value is shown as "unknown"

  @baseline @maintenance_017
  Scenario: Restart requires confirmation
    Given Maintenance is open
    When I select Restart system
    Then restart confirmation is shown with an outage warning
    And the system has not been requested to restart

  @baseline @maintenance_018
  Scenario: Cancel restart
    Given restart confirmation is open
    When I select Cancel
    Then Maintenance is selected
    And no system restart is requested

  @baseline @maintenance_019
  Scenario: Confirm restart
    Given restart confirmation is open
    When I select Reboot now
    Then a system restart is requested

  @baseline @maintenance_020
  Scenario: Return from Maintenance
    Given Maintenance is open
    When I select Back to Home
    Then Home is selected and Maintenance is hidden

  @baseline @maintenance_021
  Scenario: Maintenance audio test choices
    Given Maintenance is open
    Then the channel and music test choices are shown
