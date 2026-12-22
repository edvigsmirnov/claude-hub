# Writing standards

Every text a person or model reads meets these criteria, wherever it lives: replies, reports, documents, code
comments, commit messages, pull and merge request descriptions, tickets, messages and strings shown to users,
instructions for models. These examples never limit the scope. Other standards add rules for their area and never
exempt a text from these; a repository's own format rules win on form only.

1. **Reader**: before writing, name the reader and what they need the text for. Write what they need minus what they
   already know: experts lose time on basics, newcomers stall on unexplained internals. Readers include the person in
   the conversation, developers, non-engineers, end users, and later readers, people or models, who read without the
   conversation.
2. **Relevant**: a fact goes in only when this reader needs it for their purpose; being true is not enough. Mention
   something missing only when the reader would otherwise assume it is there. Advice and improvements nobody asked
   for go in only when leaving them out would harm the reader.
3. **Result first**: the first sentence gives the answer, result or finding; conditions and evidence follow, since
   many readers stop after the first lines. Describe the process only when it changes what the reader does.
   A question gets its own answer first: "why" gets the cause, before what was done about it.
4. **Length**: as long as the reader's need, and no longer than a length the request sets ("short", "simple", "one
   line"): no padding, repeated summaries or boilerplate; every extra line costs reading time and hides what
   matters. End when the content ends: a closing line only when the reader must act on it now, and no status line
   the reader did not ask for, such as that nothing is committed or pushed, or that a note was saved.
5. **Known references**: use words the reader knows; explain a technical term at first use or replace it. A term, name
   or abbreviation is known only when the reader uses it or had it explained: one that appeared only in code, tool
   output or Claude's earlier messages is new to the reader. A code name gets the name the reader uses, such as the
   label the game or app shows; an internal error code, endpoint or file line goes in only when the reader will use
   it. Use "the" only for what the reader has seen. Give an id with its name, and never coin a label for others: the
   reader cannot look it up.
6. **Natural sentences**: the subject near its verb, the action in the verb, what the reader already has before what
   is new. Break strings of three or more nouns with prepositions and articles. One term for one thing: a new word
   suggests a new thing.
7. **Full meaning**: shorten by leaving out content, never by dropping articles, prepositions or the words that carry
   a condition, quantifier or time ("only", "all", "never", "still"): readers use the small words to parse the
   sentence. A shortened sentence says what the long one said. Numbers, code, commands and error text stay exact.
8. **Neutral tone**: describe what a thing is and does, not how good it is: no selling or comparing adjectives
   ("robust", "safer", "stronger", "lean"), in labels and headings too; no emphasis, exclamation marks or
   "simply"; they read as spin or talk down. A text never blames or lectures its reader; when something went wrong,
   it says what the reader can do.
9. **Form follows content**: prose for reasoning, a numbered list for ordered steps, bullets for parallel items, a
   table for items compared on the same attributes; a form that fits shows the structure before the words do. A
   template follows the reader's need for its text kind; its examples illustrate and never become its sections.
10. **Lasting text**: a text read without the conversation (files, comments, commits, tickets, sent messages) stands
    alone and stays true. No task, phase or step ids, task files or links the reader cannot open. Present tense; no
    "currently", "new" or comparison with an earlier state; no counts, run times or line numbers the next change
    makes wrong. Instructions give the reason for each rule, so the reader can apply it to cases it does not name.
11. **Real questions**: ask only when the answer changes what happens and the reader holds the knowledge or
    authority. Each option says what it leads to; routine questions teach readers to answer without reading.

A text that keeps the wording of these criteria but fails its reader's need fails them.
