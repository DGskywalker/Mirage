#pragma once
// Single-threaded discrete-event kernel. Events are ordered by (ts, seq) where seq is a
// kernel-wide monotone counter assigned at scheduling time: ties never depend on pointer
// or hash order. The heap is a reserved std::vector, so steady-state scheduling performs
// no heap allocation.
#include <algorithm>
#include <cstdint>
#include <vector>

#include "mirage/types.hpp"

namespace mirage {

struct Event {
  Ts ts = 0;
  std::uint64_t seq = 0;
  std::uint32_t target = 0;  // component index
  std::uint32_t kind = 0;    // component-defined
  std::int64_t a = 0;
  std::int64_t b = 0;
};

class Component {
 public:
  virtual ~Component() = default;
  virtual void on_event(const Event& ev) = 0;
};

// Simulated clock: the kernel owns the only notion of "now".
class Clock {
 public:
  Ts now() const { return now_; }
  void advance_to(Ts t) {
    if (t > now_) now_ = t;
  }
  void reset(Ts t) { now_ = t; }

 private:
  Ts now_ = 0;
};

class Kernel {
 public:
  explicit Kernel(std::size_t reserve = 1 << 16) { heap_.reserve(reserve); }

  std::uint32_t add_component(Component* c) {
    comps_.push_back(c);
    return static_cast<std::uint32_t>(comps_.size() - 1);
  }

  // Events scheduled in the past are clamped to now (causality).
  void schedule(Ts ts, std::uint32_t target, std::uint32_t kind, std::int64_t a = 0, std::int64_t b = 0) {
    if (ts < clock_.now()) ts = clock_.now();
    heap_.push_back(Event{ts, seq_++, target, kind, a, b});
    std::push_heap(heap_.begin(), heap_.end(), Later{});
  }

  bool empty() const { return heap_.empty(); }
  Ts next_ts() const { return heap_.empty() ? kNoPx : heap_.front().ts; }

  // Process one event. Returns false if the queue is empty.
  bool step() {
    if (heap_.empty()) return false;
    std::pop_heap(heap_.begin(), heap_.end(), Later{});
    const Event ev = heap_.back();
    heap_.pop_back();
    clock_.advance_to(ev.ts);
    ++processed_;
    comps_[ev.target]->on_event(ev);
    return true;
  }

  // Process every event with ts <= t, then set now = t.
  void run_until(Ts t) {
    while (!heap_.empty() && heap_.front().ts <= t) step();
    clock_.advance_to(t);
  }

  Ts now() const { return clock_.now(); }
  void reset_clock(Ts t) { clock_.reset(t); }
  std::uint64_t processed() const { return processed_; }
  std::uint64_t scheduled() const { return seq_; }
  std::size_t pending() const { return heap_.size(); }
  std::size_t heap_capacity() const { return heap_.capacity(); }

 private:
  struct Later {
    bool operator()(const Event& x, const Event& y) const {
      return x.ts != y.ts ? x.ts > y.ts : x.seq > y.seq;
    }
  };
  std::vector<Event> heap_;
  std::vector<Component*> comps_;
  Clock clock_;
  std::uint64_t seq_ = 0;
  std::uint64_t processed_ = 0;
};

}  // namespace mirage
