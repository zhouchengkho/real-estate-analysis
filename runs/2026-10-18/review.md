# Shortlist review, 2026-10-18

Source: `shortlist.json` (12 listings) from a fully cached run. Credits spent this session: 0 (no `[live call]` lines; `.request_budget.json` stayed at 113 for 2026-10). No config changed.

## Bottom line
- Base case (25% down, 7.5%): only 4 of 12 clear break-even: Sandstone (+$395), Fairlawn (+$142), Stagg (+$14), Brompton (+$14). The last two are break-even, not cash-flowing.
- Stress case (8% management, 7% vacancy, 3% lower rent): all 12 are negative, -$51 to -$710/mo. Nothing here is a cash-flow deal at these terms. Sandstone is the only one close.
- Rent is the median of asking-rent comps with about 11% error. A 3% rent miss wipes out every base-case margin except Sandstone's. Ranks 2-12 are within noise of each other.
- Eight of the 12 are 2025/2026 new builds. Their tax is a per-city assumption (1.85% McKinney), and MUD/PID is invisible to the data and not mentioned in any description. The tax rate for new builds is therefore unverified.

## Per listing

**1. 3914 Sandstone Dr, McKinney, $359,000, +14.3%, CF +$395, stress -$51.** Best by a wide margin, but the cushion is mostly price: $120/sqft against $131-141 for the other McKinney new builds, and the same rent estimate ($3,624). 2025 build by Trophy Signature Homes, listed 45 days, cut $6k on 10/12, so there is some seller motivation. Flag `new build`; tax 1.85% is an assumption (the 2026 bill is $6,376 on $339.6k assessed, about 1.88%, consistent). HOA $53 is actual. Not an auction, lot or tenant case. To verify: certificate of occupancy and that it is truly complete, PID/MUD in Southridge, whether the price cut hints at a defect, and the actual rent for a 5-bed in that subdivision. Best candidate to pursue.

**2. 111 Fairlawn Dr, McKinney, $392,990, +4.7%, CF +$142, stress -$304.** 2026 build, listed 4 days ago, reduced $3k. The description is generic builder plan copy (the "Masters" plan, identical text to ranks 6, 7 and 9). It reads like a model or inventory home, so completion status and closing date are unknown (could be under construction). `HOA assumed` ($50 default): confirm the real HOA. The `N identical` flag did not fire (clone_count 1), but this is the same plan as #6, #7 and #9, so expect builder-lender incentives and negotiating room. Realtor estimate $384.6k is only informational for new builds.

**3. 518 Stagg St, McKinney, $410,000, +0.4%, CF +$14, stress -$433.** 2025 build, listed 2 days ago. Description says "Discounted rate options and no lender fee future refinancing may be available for qualified buyers". That is a builder/lender incentive the `incentives` flag missed (`has_specials` false). The price may be tied to a preferred lender, and the real net price is unknown. Break-even only. Skip unless the price is negotiable.

**4. 3512 Brompton Dr, McKinney, $409,990, +0.4%, CF +$14, stress -$432.** 2026 build, listed 2 days ago, reduced $6k. Generic "Winters" plan copy, same as #8. `HOA assumed`. Completion status unknown. Break-even only.

**5. 5611 Coventry Dr, Prosper, $384,900, -0.4%, CF -$12, stress -$430.** 2014 resale, 4 bed, listed 114 days, reduced $5k (latest 10/17), "Motivated Seller!". Data quality is the best of the group: actual HOA ($54), actual tax (1.90%), realtor estimate within 2.4% of price. Leverage is real (stale listing plus motivated seller), so a lower offer could turn it positive. Occupancy is not stated: confirm it is vacant and not leased. Credible, and the most negotiable.

**6. 209 Whitlow Dr, McKinney, $405,990, -0.8%, CF -$24, stress -$460.** 2026 build, 3 days listed, no reduction. "Masters" plan; `HOA assumed`. Same caveats as #2; offers nothing #2 doesn't, at a higher price.

**7. 3709 Copperwood Dr, McKinney, $409,990, -1.7%, CF -$54, stress -$490.** 2026 build, 5 days, reduced $19,500, the largest cut in this batch, which signals builder flexibility. "Masters" plan; `HOA assumed`. Negative base case.

**8. 717 Edgehurst Dr, McKinney, $422,990, -2.6%, CF -$84, stress -$530.** 2026 build, 2 days. "Winters" plan. Realtor estimate is $329,900, 22% below the ask. For a new build this is probably a bad automated value, but it is a warning about price. `HOA assumed`. Pass.

**9. 6001 Broadacre Dr, McKinney, $415,490, -3.0%, CF -$95, stress -$532.** 2026 build, 3 days. "Masters" plan. Realtor estimate $340.9k, 18% below the ask (same caveat as #8). `HOA assumed`. Pass.

**10. 5212 Bluewater Dr, Frisco, $449,999, -3.5%, CF -$118, stress -$579.** 2012 resale, listed 215 days, reduced $25,001 (9/14). "LENDER WILLING TO BUY DOWN THE RATE" is a lender-specific incentive that may mean the price is not firm. Strong leverage on price. Gated Hidden Cove (Lake Lewisville), HOA $81 actual, though amenities like multiple pools and a marina nearby make a higher true HOA plausible, so confirm. The actual tax rate of 1.605% ($8,040 on $501k assessed) looks low for Frisco/Denton and may include a homestead exemption an investor would not get. At 2.0% the monthly tax is about $150 higher, which would make the cash flow worse. 215 days could signal a problem with the house.

**11. 5501 Peregine Ln, Prosper, $399,900, -4.3%, CF -$134, stress -$552.** 2019 resale, listed 143 days, reduced $10k. The address is spelled "Peregine" in the data; the listing URL says "Peregrine". Brick, multi-generational floor plan with a bedroom and bath on each level; the layout is unusual and may not suit a typical rental family. Actual HOA ($62) and tax (1.90%). Negative; only worth it at a lower price.

**12. 3681 Keechi Creek Dr, listed as Celina, $499,999, -4.7%, CF -$184, stress -$710.** Data conflict: the data says Celina, but the description, URL and zip 75078 all say Prosper (Prosper ISD). The rent comps and the city assumptions used may therefore be for the wrong city. Rent of $4,269 for 6 beds rests on only 4 comps (the minimum), size-adjusted, so it is the shakiest rent in the set. The tax bill is currently $12,668 on $641k assessed; the model used 1.976% of price (about $9,880/yr), so the model may understate tax by around $230/mo unless it is reassessed down to the price. Priced at exactly the $500k ceiling; "priced competitively for a quick sale"; listed 5 days. Pass.

## Cross-cutting flags
- **Duplicate plans not collapsed.** Ranks 2, 6, 7 and 9 share one description ("Masters"); ranks 4 and 8 share another ("Winters"). `clone_count` is 1 for all, so the `N identical` collapse missed them. The McKinney rows are effectively two floor plans from one builder and are not independent opportunities.
- **Incentive detection missed two.** #3 (lender discount) and #10 (rate buy-down) carry lender-specific incentives, but `has_specials` is false and no `incentives` flag was shown.
- **HOA assumed on 6 of 12** (#2, #4, #6-#9; all resales have actual HOA). The $50 default is unverified.
- **Tax.** New builds use city assumptions. "Actual" rates for resales (#5, #10, #11, #12) are tax / assessment, which can include exemptions or sit on an assessment far from price (#12).
- **No MUD/PID mention in any description.** This is the absence of a flag, not proof there is none; McKinney/Prosper/Celina new-build areas commonly have special districts. Check the tax certificate.
- **Days listed / leverage.** Long listings with cuts: #10 (215d, -$25k), #11 (143d, -$10k), #5 (114d, -$5k, motivated). Fresh builder listings (2-5 days) usually have incentive room.

## Unverified
Completion/CO status of every 2026 build; HOA and special-district taxes; real insurance cost (flat 0.9% assumed); actual achieved rents (comps are asking rents); tenant or occupancy status of the resales; the Keechi Creek city mismatch; the Bluewater tax exemption question; and whether builder incentives require a specific lender.

## Top picks
1. 3914 Sandstone Dr (McKinney).
2. 5611 Coventry Dr (Prosper): cleanest data, motivated seller, 114 days.
3. 111 Fairlawn Dr (McKinney): base-case positive, but a builder spec home with an assumed HOA.
