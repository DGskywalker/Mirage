#pragma once
#include <memory>

#include "mirage/simulation.hpp"

namespace mirage {

std::unique_ptr<Agent> make_market_maker(Simulation& sim, OwnerId owner, const MarketMakerConfig& c,
                                         Pcg64 rng);
std::unique_ptr<Agent> make_momentum(Simulation& sim, OwnerId owner, const MomentumConfig& c, Pcg64 rng);
std::unique_ptr<Agent> make_noise(Simulation& sim, OwnerId owner, const NoiseConfig& c, Pcg64 rng);

}  // namespace mirage
