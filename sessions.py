"""Write the synthetic sessions of the final campaign.

    python sessions.py > evidence/final/sessions.csv

The sequences depend only on the seed, so this output is always the same.
Session IDs, keys and signatures were random and carry no information.
"""
import csv, sys
from bench import sessions
from experiment import workload

# Seeds are 41 + repeat. The load part used 8000 sessions in repeats 1 to 3,
# and the other parts used the first 2000 of the same list.
SIZES={42:8000,43:8000,44:8000,45:2000,46:2000}
GAPS=(2,8,32,64)

def main(out):
    write=csv.writer(out,lineterminator='\n')
    write.writerow(('seed','session','used_in','events','blocked'))
    for seed,n in SIZES.items():
        # The label only picks the generator's settings. It is not the decision.
        events=[s for _,s in sessions(n,seed)]
        answers=[[row[4] for row in workload(n,seed,d,'synthetic')] for d in GAPS]
        for i,s in enumerate(events):
            blocked={a[i] for a in answers}
            if len(blocked)!=1:
                raise RuntimeError('padding changed a decision')
            write.writerow((seed,i,'all' if i<2000 else 'load',s,int(blocked.pop())))

if __name__=='__main__':
    main(sys.stdout)
