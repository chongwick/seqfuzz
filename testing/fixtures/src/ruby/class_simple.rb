class Counter
  def initialize(start)
    @n = start
  end

  def bump(by)
    @n += by
  end
end
counter = Counter.new(3)
puts counter.bump(4)
