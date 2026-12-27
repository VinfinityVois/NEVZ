from ai.path_intelligence.path_search import PathSearcher


class CountingPathSearcher(PathSearcher):
    def __init__(self):
        super().__init__()
        self.normalize_calls = 0

    def _normalize_graph(self, graph):
        self.normalize_calls += 1
        return PathSearcher._normalize_graph(graph)


def test_root_to_leaf_search_normalizes_large_graph_only_once():
    graph = {node: set() for node in range(1200)}
    searcher = CountingPathSearcher()

    result = searcher.find_all_root_to_leaf_paths(graph)

    assert searcher.normalize_calls == 1
    assert result["count"] == searcher.config.max_paths
    assert result["truncated"] is True
    assert len(result["paths"]) == searcher.config.max_paths
