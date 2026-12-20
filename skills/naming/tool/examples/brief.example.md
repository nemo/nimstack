---
title: Acme Books naming
# Hard cap on OpenRouter spend for the whole run (USD)
costLimitUsd: 5
# Nice classes for the USPTO check; leave empty to let the judge infer them
trademarkClasses: [9, 42]
# Names containing any of these are dropped
avoid: [ai, ledger, book]
minLength: 4
maxLength: 12
refineRounds: 2
refineTopN: 15
maxDomainChecks: 1500
trademark:
  topN: 30
# Weights for the judge's weighted total
judgeWeights: { fit: 0.35, memorability: 0.25, radio: 0.2, distinctiveness: 0.2 }
# Roster: exact OpenRouter ids or globs (newest match wins). Omit to use the default roster.
# roster:
#   - anthropic/claude-haiku-*
#   - anthropic/claude-sonnet-*
#   - openai/gpt-*-sol
#   - thinkingmachines/inkling-2-small
---
Acme Books is a calm, trustworthy bookkeeping assistant for small creative studios
(design shops, photographers, two-to-ten person agencies). It reconciles accounts, chases
invoices and answers "can we afford this?" in plain language.

Audience: studio owners who hate spreadsheets and feel anxious about money.
Tone: warm, modern, quietly confident. Not techy, not corporate, not cute.

Names we like the feel of: Mercury, Notion, Linear, Monzo.
Names we don't: anything with "fin", "ledger", "ly"-suffix startup clichés.
