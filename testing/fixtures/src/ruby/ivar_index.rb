class Grid
  def initialize(size)
    @cells = Array.new(size, 0)
  end

  def set(i, v)
    @cells[i] = v
    @cells[i] += 1
    @cells[i + 1] ||= v
    @cells
  end
end
p Grid.new(4).set(1, 5)
