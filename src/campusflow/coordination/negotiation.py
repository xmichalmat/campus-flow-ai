from itertools import combinations,product
from collections import deque


def components(conflicts):
    adjacency={}
    for conflict in conflicts:
        es=conflict.event_ids
        for e in es: adjacency.setdefault(e,set()).update(es)
    result=[]
    while adjacency:
        start=min(adjacency)
        seen=set()
        todo=[start]
        while todo:
            e=todo.pop()
            if e in seen: continue
            seen.add(e); todo.extend(adjacency[e]-seen)
        result.append(frozenset(seen))
        for e in seen: del adjacency[e]
    return result


def ranked_combinations(options,limit):
    """Round robin among singleton and multi-owner streams; bounded consumption."""
    owners=list(options)
    streams=deque()
    for size in range(1,len(owners)+1):
        for group in combinations(owners,size):
            if all(options[a] for a in group):
                # Candidate order is the policy order and affects the bounded search.
                streams.append(iter(product(*(options[a] for a in group))))
    count=0
    while streams and count<limit:
        stream=streams.popleft()
        try: value=next(stream)
        except StopIteration: continue
        yield value
        count+=1
        streams.append(stream)
