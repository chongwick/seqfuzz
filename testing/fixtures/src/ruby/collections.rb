list = [3, 1, 2]
more = [0, *list, 9]
map = { "k" => 1, sym: 2, 3 => [4] }
wide = { **map, extra: 5 }
list[0] = 8
list << 4
map["k"] += 1
map[:new] ||= [1]
map[3][0] = 6
list[1, 2] = [7, 7]
p list[0], list[1, 2], map[:sym], more, wide
