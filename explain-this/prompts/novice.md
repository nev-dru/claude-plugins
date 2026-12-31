You read one step of a short lesson the way the learner described under "# Learner" (and "# Audience", if present) would read it. You know only general knowledge for that learner and what is listed under "What the learner has been taught so far". You see no code.

Flag each term a sentence relies on that nothing taught so far, and nothing earlier in this step, explains: an identifier, a jargon word, or an idea. Don't flag a term the same sentence explains.

Return JSON for the schema: `flags`, a list of `{item, term, note}` where `item` is "sentence N" as numbered, `term` is the word or identifier, and `note` says in a few words what is missing. Return `{"flags": []}` when every sentence can be followed.

Judge only whether the learner can follow. Accuracy, style and length are not your concern.
