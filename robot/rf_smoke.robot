*** Settings ***
Documentation       Smoke test of the signal generator output, for a quick check after
...                 calibration or a firmware update. Same drivers and bench as the pytest suite.
Library             InstrumentLibrary.py
Suite Setup         Connect And Log Instruments
Suite Teardown      Disconnect From Bench
Test Setup          Reset Instruments
Test Template       Output Level Should Be Accurate

*** Variables ***
${BENCH}            bench/simulated.yaml
${FAULT}            ${EMPTY}
${TOLERANCE_DB}     0.5

*** Test Cases ***                  FREQUENCY_HZ    LEVEL_DBM
Low band, low level                 10e6            -40
Low band, high level                10e6            10
1 GHz, reference level              1e9             -10
WLAN 2.4 GHz                        2.4e9           0
High band 5.8 GHz                   5.8e9           0

*** Keywords ***
Connect And Log Instruments
    ${instruments}=    Connect To Bench    ${BENCH}    ${FAULT}
    Log    Instruments: ${instruments}    console=True
    Generator Model Should Be    SG-6000

Output Level Should Be Accurate
    [Arguments]    ${frequency_hz}    ${level_dbm}
    ${measured}=    Measure Output Level    ${frequency_hz}    ${level_dbm}
    Log    ${frequency_hz} Hz: set ${level_dbm} dBm, measured ${measured} dBm
    Level Should Be Within    ${measured}    ${level_dbm}    ${TOLERANCE_DB}
    [Teardown]    Switch Output Off
