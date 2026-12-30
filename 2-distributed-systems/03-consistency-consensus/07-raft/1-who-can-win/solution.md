A voter grants its vote if the candidate's last entry has a higher term than its own, or the same last term and an index at least as large. The last entries are: S2 (term 3, index 5), S3 (term 3, index 4), S4 (term 2, index 6), S5 (term 1, index 2).

- **S2 can win.** Its log is at least as up to date as everyone's: S3, S4 and S5 would all vote for it. With its own vote that's 4 of 5.
- **S3 can win.** S4 (last term 2) and S5 (last term 1) vote for it; S2 refuses (same last term 3, but S2's log is longer). S3 + S4 + S5 = 3 of 5, a majority.
- **S4 can't win.** It has the longest log, but its last term is 2. S2 and S3 have last term 3 and refuse. Only S5 votes for it: 2 of 5. Length only breaks ties between equal last terms.
- **S5 can't win.** Everyone has a more up-to-date log. It gets only its own vote.

Note that S2 and S3 both have every committed entry (1 to 4), and S4, which lacks entry 4 from term 3, can't win. That's the election restriction doing its job: whoever wins has every committed entry. If S3 wins, S2's entry 5 (never committed) will be overwritten, which is fine.
