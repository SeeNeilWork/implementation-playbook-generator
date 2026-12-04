# Interface testing - lab orders + results
Date: 2026-04-08
Attendees: Theo Brannick, Rafi Quennell (Sableford IT contractor), Gus, Wren

tested outbound orders + inbound results w/ Kestrelline Reference Lab
- orders interface test FAILED: ORM msgs rejected, ordering provider ID mapped to wrong field
- results inbound ok for 3 of 5 test pts, 2 stuck in error queue
Risk: if lab interface not fixed by 4/24 we cant go live 5/4 (no paper fallback for orders)
Action: @Theo fix provider ID mapping + re-send test msgs
Action: @Rafi Quennell confirm VPN tunnel to Kestrelline stays up after hrs
Milestone: interface retest - 4/22
Q: does Kestrelline need 2 wks notice for prod cutover?
