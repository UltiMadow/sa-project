{
  "schema": "loopinv-ice-v1",
  "program_sha256": "1937dbbe5d13f4691b12b987db50bb987b06b6224e4bb8584394f5a7f86aab12",
  "variables": ["x", "y"],
  "examples": [
    ["exit", [1000, 1000], null],
    ["initialization", [0, 0], null],
    ["preservation", [999, 999], [1000, 1000]],
    ["preservation", [0, 0], [1, 1]],
    ["preservation", [1, 1], [2, 0]],
    ["preservation", [2, 0], [3, 1]],
    ["preservation", [1, 1], [2, 2]]
  ]
}
