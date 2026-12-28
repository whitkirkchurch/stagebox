@acceptance
Feature: Independent lighting zone controls
  Each zone owns exclusive brightness and colour layers and retains its colour preference while Off.

  @approved_change @lighting_zones_001
  Scenario: Present brightness and colour rows
    Given the zone controls are displayed
    Then Stage has Off Half and Full on one Brightness row
    And Stage has no colour controls while Hall has White and Mixed

  @approved_change @lighting_zones_002
  Scenario: Choose a mixer preference while Off
    Given the zone controls are displayed with Hall Off
    When Spooky is selected in the Hall mixer
    Then no lighting function is started
    And Mixed is highlighted while Hall remains Off
    When Hall Full is selected
    Then Hall brightness and the preferred Spooky mixer run together

  @approved_change @lighting_zones_003
  Scenario: Zone Off retains the colour preference
    Given Stage and Hall are lit with the Spooky Hall mixer
    When Hall Off is selected
    Then both Hall layers stop and Stage remains lit
    When Hall Full is selected again
    Then the Spooky Hall mixer resumes

  @approved_change @lighting_zones_004
  Scenario: Brightness changes preserve colour animations
    Given Stage and Hall are lit with the Spooky Hall mixer
    When Stage changes from Full to Half
    Then only Stage brightness is replaced
    And Hall remains lit with the same mixer

  @approved_change @lighting_zones_005
  Scenario: Each zone can run a different mixer
    Given both zones have independently configured mixers
    When Stage selects RGB and Hall selects Spooky
    Then each zone runs its own mixer and remembers its own choices

  @approved_change @lighting_zones_006
  Scenario: Missing scene health recovers without disabling working controls
    Given the zone controls are displayed
    When an expected Hall mixer function disappears
    Then lighting health reports the missing function
    And Stage brightness and zone Off remain usable
    When that function is discovered again
    Then lighting function health recovers
