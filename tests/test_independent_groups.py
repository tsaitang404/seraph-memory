"""Source independence components match the original transitive coalescer."""
import random,unittest
from seraph_platform.promotion import _independent_groups

def original(eligible):
    groups=[]
    for candidate in eligible:
        tokens={('family',candidate['family']),('hash',candidate['content_hash'])}|{('family',family) for family in candidate['ancestor_families']}|{('root',root) for root in candidate['roots']}
        merged={candidate['source_id']};remaining=[]
        for members,keys in groups:
            if keys&tokens:merged|=members;tokens|=keys
            else:remaining.append((members,keys))
        # A new bridge may join groups inspected before its tokens expanded.
        changed=True
        while changed:
            changed=False;next_groups=[]
            for members,keys in remaining:
                if keys&tokens:merged|=members;tokens|=keys;changed=True
                else:next_groups.append((members,keys))
            remaining=next_groups
        groups=remaining+[(merged,tokens)]
    return sorted(sorted(members) for members,_ in groups)


class IndependentGroupsTests(unittest.TestCase):
    def candidate(self,index,**fields):
        return {'source_id':str(index),'family':'family-'+str(index),
                'content_hash':'hash-'+str(index),'ancestor_families':[],'roots':[],**fields}

    def test_bridge_merges_previously_separate_groups(self):
        rows=[self.candidate(0),self.candidate(1),self.candidate(2,ancestor_families=['family-0','family-1'])]
        self.assertEqual(_independent_groups(rows),[['0','1','2']])
        self.assertEqual(_independent_groups(list(reversed(rows))),[['0','1','2']])

    def test_same_values_in_different_token_namespaces_do_not_merge(self):
        rows=[self.candidate(0,family='shared'),self.candidate(1,content_hash='shared'),self.candidate(2,roots=['shared'])]
        self.assertEqual(_independent_groups(rows),[['0'],['1'],['2']])

    def test_empty_duplicate_and_maximum_independent_sources(self):
        self.assertEqual(_independent_groups([]),[])
        item=self.candidate(0)
        self.assertEqual(_independent_groups([item,item]),[['0']])
        rows=[self.candidate(i) for i in range(98)]
        self.assertEqual(_independent_groups(rows),original(rows))
        self.assertEqual(len(_independent_groups(rows)),98)

    def test_deterministic_random_graphs_match_original_and_order_is_irrelevant(self):
        rng=random.Random(13207)
        for case in range(300):
            rows=[self.candidate(i,family=str(rng.randrange(20)),content_hash=str(rng.randrange(20)),
                    ancestor_families=[str(rng.randrange(20)) for _ in range(rng.randrange(3))],
                    roots=[str(rng.randrange(20)) for _ in range(rng.randrange(3))])
                  for i in range(rng.randrange(99))]
            expected=original(rows)
            self.assertEqual(_independent_groups(rows),expected,case)
            rng.shuffle(rows);self.assertEqual(_independent_groups(rows),expected,case)
