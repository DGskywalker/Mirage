// pybind11 bindings for the Mirage core.
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include "mirage/hawkes.hpp"
#include "mirage/recorder.hpp"
#include "mirage/simulation.hpp"

namespace py = pybind11;
using namespace mirage;

#ifndef MIRAGE_BUILD_TYPE
#define MIRAGE_BUILD_TYPE "unknown"
#endif

namespace {

template <class T>
std::vector<T> to_vec(const py::array_t<T, py::array::c_style | py::array::forcecast>& a) {
  const auto r = a.template unchecked<1>();
  std::vector<T> v(static_cast<std::size_t>(r.shape(0)));
  for (py::ssize_t i = 0; i < r.shape(0); ++i) v[static_cast<std::size_t>(i)] = r(i);
  return v;
}

template <class T>
py::array_t<T> to_np(const std::vector<T>& v) {
  py::array_t<T> a(static_cast<py::ssize_t>(v.size()));
  auto w = a.template mutable_unchecked<1>();
  for (std::size_t i = 0; i < v.size(); ++i) w(static_cast<py::ssize_t>(i)) = v[i];
  return a;
}

py::object px_or_none(Px p) { return p == kNoPx ? py::none() : py::object(py::int_(p)); }

py::tuple l1_tuple(const L1& l) {
  return py::make_tuple(px_or_none(l.bid), l.bid_qty, px_or_none(l.ask), l.ask_qty);
}

py::dict order_dict(const OwnOrderState& o, Qty ahead) {
  py::dict d;
  d["id"] = o.id;
  d["side"] = static_cast<int>(o.side);
  d["type"] = static_cast<int>(o.type);
  d["px"] = o.px;
  d["qty"] = o.qty;
  d["filled"] = o.filled;
  d["leaves"] = o.qty - o.filled;
  d["status"] = static_cast<int>(o.status);
  d["reason"] = reject_name(o.reason);
  d["submit_ts"] = o.submit_ts;
  d["arrive_ts"] = o.arrive_ts;
  d["done_ts"] = o.done_ts;
  d["avg_px"] = o.filled > 0 ? o.notional / static_cast<double>(o.filled) : 0.0;
  d["ahead"] = ahead;
  d["shadow"] = o.shadow;
  return d;
}

}  // namespace

PYBIND11_MODULE(_core, m) {
  m.doc() = "Mirage C++ simulation core";

  py::enum_<Side>(m, "Side").value("Buy", Side::Buy).value("Sell", Side::Sell);
  py::enum_<OrdType>(m, "OrdType")
      .value("Limit", OrdType::Limit)
      .value("Market", OrdType::Market)
      .value("IOC", OrdType::IOC)
      .value("FOK", OrdType::FOK)
      .value("PostOnly", OrdType::PostOnly);
  py::enum_<Stp>(m, "Stp")
      .value("None_", Stp::None)
      .value("CancelTaker", Stp::CancelTaker)
      .value("CancelMaker", Stp::CancelMaker);
  py::enum_<OwnStatus>(m, "OwnStatus")
      .value("InFlight", OwnStatus::InFlight)
      .value("Working", OwnStatus::Working)
      .value("Filled", OwnStatus::Filled)
      .value("Cancelled", OwnStatus::Cancelled)
      .value("Rejected", OwnStatus::Rejected);

#define RW(cls, f) .def_readwrite(#f, &cls::f)
  py::class_<InstrumentSpec>(m, "InstrumentSpec")
      .def(py::init<>()) RW(InstrumentSpec, tick_size) RW(InstrumentSpec, lot_size)
          RW(InstrumentSpec, tick_multiple) RW(InstrumentSpec, lot_multiple);
  py::class_<LatencyConfig>(m, "LatencyConfig")
      .def(py::init<>()) RW(LatencyConfig, model) RW(LatencyConfig, submit_us) RW(LatencyConfig, cancel_us)
          RW(LatencyConfig, md_us) RW(LatencyConfig, sigma);
  py::class_<FeeTier>(m, "FeeTier").def(py::init<>()).def(py::init([](double v, double mk, double tk) {
    return FeeTier{v, mk, tk};
  })) RW(FeeTier, min_volume) RW(FeeTier, maker_bps) RW(FeeTier, taker_bps);
  py::class_<FeeConfig>(m, "FeeConfig").def(py::init<>()) RW(FeeConfig, tiers) RW(FeeConfig, volume_30d);
  py::class_<ImpactConfig>(m, "ImpactConfig")
      .def(py::init<>()) RW(ImpactConfig, enabled) RW(ImpactConfig, g0_ticks) RW(ImpactConfig, tau0_s)
          RW(ImpactConfig, beta) RW(ImpactConfig, delta) RW(ImpactConfig, vbar_lots) RW(ImpactConfig, tick_ms)
              RW(ImpactConfig, horizon_s);
  py::class_<QueueConfig>(m, "QueueConfig").def(py::init<>()) RW(QueueConfig, model) RW(QueueConfig, bias);
  py::class_<ReactConfig>(m, "ReactConfig")
      .def(py::init<>()) RW(ReactConfig, resilience_s) RW(ReactConfig, p_reroute) RW(ReactConfig, p_delay)
          RW(ReactConfig, p_cancel) RW(ReactConfig, reroute_ticks) RW(ReactConfig, delay_mean_ms);
  py::class_<RiskConfig>(m, "RiskConfig")
      .def(py::init<>()) RW(RiskConfig, max_order_qty) RW(RiskConfig, max_notional)
          RW(RiskConfig, max_position) RW(RiskConfig, price_band_bps) RW(RiskConfig, max_msgs)
              RW(RiskConfig, msg_window_s) RW(RiskConfig, kill_switch);
  py::class_<MarketMakerConfig>(m, "MarketMakerConfig")
      .def(py::init<>()) RW(MarketMakerConfig, count) RW(MarketMakerConfig, gamma)
          RW(MarketMakerConfig, sigma_ticks) RW(MarketMakerConfig, horizon_s) RW(MarketMakerConfig, k)
              RW(MarketMakerConfig, quote_lots) RW(MarketMakerConfig, refresh_ms)
                  RW(MarketMakerConfig, max_inventory_lots) RW(MarketMakerConfig, inventory_unit_lots)
                      RW(MarketMakerConfig, tox_horizon_ms) RW(MarketMakerConfig, tox_sensitivity)
                          RW(MarketMakerConfig, tox_decay) RW(MarketMakerConfig, min_half_spread_ticks);
  py::class_<MomentumConfig>(m, "MomentumConfig")
      .def(py::init<>()) RW(MomentumConfig, count) RW(MomentumConfig, mu) RW(MomentumConfig, alpha)
          RW(MomentumConfig, beta) RW(MomentumConfig, lookback_s) RW(MomentumConfig, size_mu)
              RW(MomentumConfig, size_sigma) RW(MomentumConfig, max_slip_ticks)
                  RW(MomentumConfig, move_threshold_ticks);
  py::class_<NoiseConfig>(m, "NoiseConfig")
      .def(py::init<>()) RW(NoiseConfig, count) RW(NoiseConfig, market_rate) RW(NoiseConfig, limit_rate)
          RW(NoiseConfig, cancel_rate) RW(NoiseConfig, size_mu) RW(NoiseConfig, size_sigma)
              RW(NoiseConfig, depth_p) RW(NoiseConfig, max_resting) RW(NoiseConfig, max_slip_ticks);
  py::class_<SimConfig>(m, "SimConfig")
      .def(py::init<>()) RW(SimConfig, seed) RW(SimConfig, rho) RW(SimConfig, mode) RW(SimConfig, inst)
          RW(SimConfig, stp) RW(SimConfig, latency) RW(SimConfig, fees) RW(SimConfig, impact)
              RW(SimConfig, queue) RW(SimConfig, react) RW(SimConfig, risk) RW(SimConfig, mm)
                  RW(SimConfig, mom) RW(SimConfig, noise) RW(SimConfig, synthetic_mid)
                      RW(SimConfig, fundamental_sigma_ticks) RW(SimConfig, fundamental_jump_share)
                          RW(SimConfig, fundamental_jump_rate) RW(SimConfig, record_mids)
                              RW(SimConfig, record_prints) RW(SimConfig, book_log2);
#undef RW

  py::class_<Simulation>(m, "Simulation")
      .def(py::init<const SimConfig&>())
      .def(
          "load_history",
          [](Simulation& s, py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> ts,
             py::array_t<std::uint8_t, py::array::c_style | py::array::forcecast> kind,
             py::array_t<std::uint8_t, py::array::c_style | py::array::forcecast> side,
             py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> px,
             py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> qty,
             py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> aux,
             py::array_t<std::uint8_t, py::array::c_style | py::array::forcecast> snap_side,
             py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> snap_px,
             py::array_t<std::int64_t, py::array::c_style | py::array::forcecast> snap_qty) {
            HistData h;
            h.ts = to_vec(ts);
            h.kind = to_vec(kind);
            h.side = to_vec(side);
            h.px = to_vec(px);
            h.qty = to_vec(qty);
            h.aux = to_vec(aux);
            h.snap_side = to_vec(snap_side);
            h.snap_px = to_vec(snap_px);
            h.snap_qty = to_vec(snap_qty);
            const auto n = h.ts.size();
            if (h.kind.size() != n || h.side.size() != n || h.px.size() != n || h.qty.size() != n ||
                h.aux.size() != n)
              throw std::invalid_argument("history columns must have equal length");
            for (std::size_t i = 1; i < n; ++i)
              if (h.ts[i] < h.ts[i - 1])
                throw std::invalid_argument("history timestamps must be non-decreasing");
            s.load_history(std::move(h));
          },
          py::arg("ts"), py::arg("kind"), py::arg("side"), py::arg("px"), py::arg("qty"), py::arg("aux"),
          py::arg("snap_side"), py::arg("snap_px"), py::arg("snap_qty"))
      .def("start", &Simulation::start)
      .def("run_until", &Simulation::run_until)
      .def("step", &Simulation::step)
      .def_property_readonly("now", &Simulation::now)
      .def(
          "submit",
          [](Simulation& s, int side, int type, Px px, Qty qty) {
            return s.submit(static_cast<Side>(side), static_cast<OrdType>(type), px, qty);
          },
          py::arg("side"), py::arg("type"), py::arg("px"), py::arg("qty"))
      .def("cancel", &Simulation::cancel)
      .def("order",
           [](const Simulation& s, OrderId id) -> py::object {
             const auto* o = s.order(id);
             if (!o) return py::none();
             return order_dict(*o, s.queue_ahead(id));
           })
      .def("drain_fills",
           [](Simulation& s) {
             const auto f = s.drain_fills();
             std::vector<std::int64_t> ts, px, qty;
             std::vector<std::uint64_t> id;
             std::vector<std::int8_t> side, maker, invis;
             std::vector<double> fee;
             for (const auto& r : f) {
               ts.push_back(r.ts);
               id.push_back(r.id);
               side.push_back(static_cast<std::int8_t>(r.side));
               px.push_back(r.px);
               qty.push_back(r.qty);
               maker.push_back(r.maker);
               invis.push_back(r.invisible);
               fee.push_back(r.fee);
             }
             py::dict d;
             d["ts"] = to_np(ts);
             d["id"] = to_np(id);
             d["side"] = to_np(side);
             d["px"] = to_np(px);
             d["qty"] = to_np(qty);
             d["maker"] = to_np(maker);
             d["invisible"] = to_np(invis);
             d["fee"] = to_np(fee);
             return d;
           })
      .def("strategy_l1", [](const Simulation& s) { return l1_tuple(s.strategy_l1()); })
      .def("market_l1", [](const Simulation& s) { return l1_tuple(s.market_l1()); })
      .def_property_readonly("position", &Simulation::position)
      .def_property_readonly("cash", &Simulation::cash)
      .def_property_readonly("fees_paid", &Simulation::fees_paid)
      .def("open_qty", [](const Simulation& s, int side) { return s.open_qty(static_cast<Side>(side)); })
      .def("queue_ahead", &Simulation::queue_ahead)
      .def(
          "depth",
          [](const Simulation& s, int side, std::size_t n, std::uint32_t mask) {
            std::vector<Px> px(n);
            std::vector<Qty> q(n);
            const auto k = s.book().depth(static_cast<Side>(side), n, px.data(), q.data(), mask);
            px.resize(k);
            q.resize(k);
            return py::make_tuple(to_np(px), to_np(q));
          },
          py::arg("side"), py::arg("n"), py::arg("mask") = kMaskHist | kMaskAgent)
      .def("level_qty",
           [](const Simulation& s, int side, Px px, std::uint32_t mask) {
             return s.book().level_mask_qty(static_cast<Side>(side), px, mask);
           })
      .def("prints",
           [](const Simulation& s) {
             const auto& p = s.prints();
             std::vector<std::int64_t> ts, px, qty;
             std::vector<std::int8_t> ag, tc, mc;
             for (const auto& r : p) {
               ts.push_back(r.ts);
               px.push_back(r.px);
               qty.push_back(r.qty);
               ag.push_back(static_cast<std::int8_t>(r.aggressor));
               tc.push_back(static_cast<std::int8_t>(r.taker_cls));
               mc.push_back(static_cast<std::int8_t>(r.maker_cls));
             }
             py::dict d;
             d["ts"] = to_np(ts);
             d["px"] = to_np(px);
             d["qty"] = to_np(qty);
             d["aggressor"] = to_np(ag);
             d["taker_cls"] = to_np(tc);
             d["maker_cls"] = to_np(mc);
             return d;
           })
      .def("mids",
           [](const Simulation& s) {
             const auto& p = s.mids();
             std::vector<std::int64_t> ts, m2, b, a, bq, aq;
             for (const auto& r : p) {
               ts.push_back(r.ts);
               m2.push_back(r.mid2);
               b.push_back(r.bid);
               a.push_back(r.ask);
               bq.push_back(r.bid_qty);
               aq.push_back(r.ask_qty);
             }
             py::dict d;
             d["ts"] = to_np(ts);
             d["mid2"] = to_np(m2);
             d["bid"] = to_np(b);
             d["ask"] = to_np(a);
             d["bid_qty"] = to_np(bq);
             d["ask_qty"] = to_np(aq);
             return d;
           })
      .def("full_hash", &Simulation::full_hash)
      .def("market_hash", &Simulation::market_hash)
      .def("stats",
           [](Simulation& s) {
             py::dict d;
             d["events_processed"] = s.events_processed();
             d["full_records"] = s.full_records();
             d["market_records"] = s.market_records();
             d["book_orders"] = s.book().order_count();
             d["book_recentres"] = s.book().stats().recentres;
             d["pool_grows"] = s.book().stats().pool_grows;
             d["agents"] = s.agent_count();
             d["risk_rejects"] = s.risk().total_rejects();
             d["impact_shift"] = s.impact_shift();
             if (auto* f = s.feed()) {
               d["rerouted"] = f->rerouted();
               d["delayed"] = f->delayed();
               d["cancelled"] = f->cancelled();
               d["dropped"] = f->dropped();
               d["dropped_qty"] = f->dropped_qty();
               d["cursor"] = f->cursor();
             }
             return d;
           })
      .def_property_readonly("public_volume", &Simulation::public_volume)
      .def_property_readonly("public_notional", &Simulation::public_notional)
      .def_property_readonly("impact_shift", &Simulation::impact_shift)
      .def("impact_now", &Simulation::impact_now)
      .def("kill_switch", [](Simulation& s) { s.risk_mut().kill(); })
      .def("agent_inventories",
           [](const Simulation& s) {
             std::vector<Qty> v;
             for (std::size_t i = 0; i < s.agent_count(); ++i) v.push_back(s.agent_inventory(i));
             return v;
           })
      .def("check_invariants", [](const Simulation& s) { return s.book().check_invariants(); });

  m.def(
      "hawkes_loglik",
      [](py::array_t<double, py::array::c_style | py::array::forcecast> t,
         py::array_t<std::int32_t, py::array::c_style | py::array::forcecast> k, int D, double T,
         py::array_t<double, py::array::c_style | py::array::forcecast> mu,
         py::array_t<double, py::array::c_style | py::array::forcecast> alpha,
         py::array_t<double, py::array::c_style | py::array::forcecast> beta, bool grad) {
        if (t.size() != k.size()) throw std::invalid_argument("times/types length mismatch");
        if (mu.size() != D || beta.size() != D || alpha.size() != D * D)
          throw std::invalid_argument("bad parameter shapes");
        HawkesEval e;
        {
          py::gil_scoped_release rel;
          e = hawkes_loglik(t.data(), k.data(), static_cast<std::size_t>(t.size()), D, T, mu.data(),
                            alpha.data(), beta.data(), grad);
        }
        return py::make_tuple(e.loglik, to_np(e.g_mu), to_np(e.g_alpha), to_np(e.g_beta));
      },
      py::arg("times"), py::arg("types"), py::arg("D"), py::arg("T"), py::arg("mu"), py::arg("alpha"),
      py::arg("beta"), py::arg("grad") = true);
  m.def("hawkes_residuals", [](py::array_t<double, py::array::c_style | py::array::forcecast> t,
                               py::array_t<std::int32_t, py::array::c_style | py::array::forcecast> k, int D,
                               py::array_t<double, py::array::c_style | py::array::forcecast> mu,
                               py::array_t<double, py::array::c_style | py::array::forcecast> alpha,
                               py::array_t<double, py::array::c_style | py::array::forcecast> beta) {
    const auto r = hawkes_residuals(t.data(), k.data(), static_cast<std::size_t>(t.size()), D, mu.data(),
                                    alpha.data(), beta.data());
    py::list out;
    for (const auto& v : r) out.append(to_np(v));
    return out;
  });
  m.def("blake3_hex", [](py::bytes b) {
    const std::string s = b;
    return blake3_hex(s.data(), s.size());
  });
  m.def("pcg64_draws", [](std::uint64_t seed, const std::string& label, int n) {
    auto r = derive_rng(seed, label);
    std::vector<std::uint64_t> v(static_cast<std::size_t>(n));
    for (auto& x : v) x = r.next();
    return to_np(v);
  });
  m.def("build_info", []() {
    py::dict d;
#if defined(__clang__)
    d["compiler"] = std::string("clang ") + __clang_version__;
#elif defined(__GNUC__)
    d["compiler"] = std::string("gcc ") + __VERSION__;
#else
    d["compiler"] = "unknown";
#endif
    d["build_type"] = MIRAGE_BUILD_TYPE;
    d["cxx_standard"] = static_cast<long>(__cplusplus);
    return d;
  });
  m.attr("MASK_HIST") = kMaskHist;
  m.attr("MASK_AGENT") = kMaskAgent;
  m.attr("MASK_OWN") = kMaskOwn;
  m.attr("MASK_ALL") = kMaskAll;
}
