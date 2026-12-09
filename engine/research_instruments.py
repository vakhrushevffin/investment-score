"""Price-only instruments. The fundamental registry is independent."""
BENCHMARK = "SPY"
RESEARCH = "QQQ"
PRICE_ONLY = frozenset((BENCHMARK, RESEARCH))
