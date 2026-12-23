def attempt(limit)
  tries = 0
  begin
    tries += 1
    raise ArgumentError, "again" if tries < limit
    raise "plain" if tries > 5
    tries
  rescue ArgumentError, TypeError => e
    puts e.message
    retry
  rescue
    raise
  else
    tries * 2
  ensure
    puts "done"
  end
end
p attempt(3)
quiet = Integer("zz") rescue -1
p quiet
