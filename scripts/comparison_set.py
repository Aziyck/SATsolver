"""
The comparison set: the formulas that scripts/compare_solvers.py runs.

MAIN_SET holds the eight families of docs/plans/solver-techniques.md, SMALL_SET
the formulas for DPLL, and OTHER_SIZES what the pilot tries beside them. The
sizes and the numbers of formulas are a starting point: the pilot can change
them, and they stay fixed from the first pass mark run on.

Each entry holds the CNF hash of its formula (ADR 0009; the plan calls it the
fingerprint). load_formula refuses a formula with another one, so an entry is
the same formula on each machine. To add an entry, write it with an empty hash:
the error of load_formula gives the right one.

The status of each entry was checked with CaDiCaL 1.9.5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sat_core.models import STATUS_SAT as SAT, STATUS_UNSAT as UNSAT


@dataclass(frozen=True)
class Satlib:
    """A file of a SATLIB archive; `archive` is its path below SATLIB_URL in compare_solvers.py."""

    archive: str
    file: str


@dataclass(frozen=True)
class Encoded:
    """A formula that our own encoder builds."""

    problem: str
    params: dict[str, Any]


@dataclass(frozen=True)
class Entry:
    name: str
    source: Satlib | Encoded
    status: str
    cnf_sha256: str


def _satlib(archive: str, *rows: tuple[str, str, str]) -> tuple[Entry, ...]:
    return tuple(Entry(file.removesuffix(".cnf"), Satlib(archive, file), status, sha256) for file, status, sha256 in rows)


def _encoded(name: str, problem: str, params: dict[str, Any], *rows: tuple[int, str, str]) -> tuple[Entry, ...]:
    """One entry for each row; a row starts with the seed of the generator."""

    return tuple(Entry(f"{name}-{seed}", Encoded(problem, {**params, "seed": seed}), status, sha256) for seed, status, sha256 in rows)


MAIN_SET: dict[str, tuple[Entry, ...]] = {
    "Random 3-SAT, 200 variables": _satlib(
        "RND3SAT/uf200-860.tar.gz",
        ("uf200-01.cnf", SAT, "ef43b0db7973fde3c5a7c884cdda08f0acd3687eeb5de6144c0bbb6b39f66e17"),
        ("uf200-02.cnf", SAT, "1ae9f0706c50c882d238d7308cff70d63b60029e3911bb17b34c4f7e1c35d719"),
        ("uf200-03.cnf", SAT, "917fad2fe9ce4b4183210fcd925e7eccec88082a040f070b37b018fd8eeff345"),
        ("uf200-04.cnf", SAT, "6cec7bd236cc08bb0b4db48686cb70de3b5a28163c43a5683331f343b118895a"),
        ("uf200-05.cnf", SAT, "099d9cfd2b617fe020f8c31e3a9d0dfeb9df127c44166ffb9ca15049d3734f07"),
        ("uf200-06.cnf", SAT, "cef656ef8cf328a873a566bafa2bd9947eea87dfdf9b0478f8a32cca729fbd08"),
        ("uf200-07.cnf", SAT, "4d9522a7a692504212e278ccfd68c3115a710ca68682685d9a175fa8948e80d2"),
        ("uf200-08.cnf", SAT, "c576b953bf3e38560b1220f361a68e94c954455de57f08e140b1a39ad85553de"),
        ("uf200-09.cnf", SAT, "2f12da2cb5e4ff07ff0971340afd5ce206f739aabde242e1bd1521610910fb2e"),
        ("uf200-010.cnf", SAT, "97efea4cb6b1da7a081b875466d20f08e6942d3f23b85f983f6d7663b6bfa0fb"),
    ),
    "Random 3-SAT, 150 variables": _satlib(
        "RND3SAT/uuf150-645.tar.gz",
        ("uuf150-01.cnf", UNSAT, "82591f06020a972082a9ea1daff1161661d06a26cd71fa78bef5c63a9ffb6c48"),
        ("uuf150-02.cnf", UNSAT, "36948221ddddd533486fa2b29573b0da034c75c8d7bf5195d21a8ef891da96cd"),
        ("uuf150-03.cnf", UNSAT, "7c5aead77b63bd492ae0b5ee05ec9f8045006aa5b650e9de980cd399da4772ac"),
        ("uuf150-04.cnf", UNSAT, "ccd27bc572c9928972fc8b56c3ad6b53495a9fb6f81372fe18fe90013a7e78ea"),
        ("uuf150-05.cnf", UNSAT, "88192aee903392ddd9d7b84392a8c8417b0bfb3ec962b7be1f6c4cd0f8b0c4b8"),
        ("uuf150-06.cnf", UNSAT, "b2b651dfbff2e696ce7f7ae7709353df00b0848bfe1bab13c69366b719471afc"),
        ("uuf150-07.cnf", UNSAT, "2a05dcd4a9b463f3ffe6bddbac5a2a5cee12b9a7f113a3f77a283bb08cdfee33"),
        ("uuf150-08.cnf", UNSAT, "2d5925cb59688897af3b28b55620e110ea78460881144b18c595087d2ce47fa2"),
        ("uuf150-09.cnf", UNSAT, "92521ac89c5eda471bb019f954daf64b47d23da4c634b7d730dc7868678cad46"),
        ("uuf150-010.cnf", UNSAT, "b00c52e568510e380f15ef7d02a553e0c8ec5c06752cd60bf2c783bf0bc90b59"),
    ),
    "Flat graph colouring": _satlib(
        "GCP/flat200-479.tar.gz",
        ("flat200-1.cnf", SAT, "b207baf73e5ecb68de52aac7f10e9830b98d914af81c8b47c45332a5d82be77d"),
        ("flat200-2.cnf", SAT, "c6ce3b271d6f607e4cc84ec7b609f6a9c762a6b03185002178e9ca6d4b5b3fe7"),
        ("flat200-3.cnf", SAT, "ce6f50aa797ae3c018d657a67df73182195f00f959ffa64fe11a76e554fba38d"),
        ("flat200-4.cnf", SAT, "bdcff94151db4f4e113baa7b0cf0151ccaa9167e99f1852e0630b22622fa60ea"),
        ("flat200-5.cnf", SAT, "eed19c28bb66c93b34f5336ef4bfc06a04f460ee8d98af817ade9f72eaea6a99"),
        ("flat200-6.cnf", SAT, "f226d5b9166f74ed4110970c2f757e4f6c5edc874a7bc20e4a2c802492c3027e"),
        ("flat200-7.cnf", SAT, "985be392b751a4b992873975033a5d33e099ec7c31450b1170d510762d0dbe05"),
        ("flat200-8.cnf", SAT, "1c75890d6f019db971c178d0e9a960b703bb95e7ed05510a58c0e8b212811ba6"),
        ("flat200-9.cnf", SAT, "06e77563c6b23d63c32a1239c3b247399805ca027a0251d8836c765565a5def5"),
        ("flat200-10.cnf", SAT, "0d32ca1a86e923471fa3593e448c233e74e6ab068150c31627bc9c070c5070fd"),
    ),
    "Logistics planning": _satlib(
        "PLANNING/Logistics/logistics.tar.gz",
        ("logistics.a.cnf", SAT, "f87a4a1d490b0be3f2f18069fcdef3b90bbbf505cc2792069711d23de05f2440"),
        ("logistics.b.cnf", SAT, "f4781f038136df6a76b5ab2eeb20dc53f99f30c9b4b6d6322afcba7765714a1d"),
        ("logistics.c.cnf", SAT, "6cc20ad2a40f458869e0dd8b82d709f5b093295d43bffb6d5bbb1ba1b6a61577"),
        ("logistics.d.cnf", SAT, "59faa5878ecbff09227b262965b36ace6f298849b5c53148145dac6d04d46278"),
    ),
    "Sudoku 25x25, 40% givens": _encoded(
        "sudoku25",
        "sudoku",
        {"source": "generated", "size": 25, "givens": 40},
        (1, SAT, "ac774027807e3ce2f8f7683aaa56b546dc4e3f9e366bf006e84034de660a73f4"),
        (2, SAT, "f968a6abbba95bc0d8b50f5340e9d0c10752ca880f80cb5dee60b9869dd12234"),
        (3, SAT, "532facadfc347b95271abba6b8cff0889be648fe1ae84be4f13e972747977921"),
        (4, SAT, "98c39569c6664ede2e86c5317f929f7f2611468c637ae2bd33827336fcbe1d17"),
        (5, SAT, "b0acf49b07a140b7e42da31cd4e8bc4ac944691cc36934fc5b67d415f2e45b99"),
        (6, SAT, "41cf59f3b016769224048451f586a339b5bf08c1b8f2fca0eebd1011dfd75d98"),
        (7, SAT, "ec2bec3ae30e0f4819169ccb9a27ebc6738c295748cdade57e7773b901c8017a"),
        (8, SAT, "9301de528dd2acc8c1645802a49f51ae002dad4d2c4207f6816073075644da55"),
        (9, SAT, "80d7ad1850c9cc161b7fe68fbd8bc758fcfd626d8c0f0abea1cde87ef8910a68"),
        (10, SAT, "75472f892c95da158d183e928f0c61cf610e89734bf71fe31d8700d589b48b10"),
    ),
    "3-colouring, 250 nodes, degree 4.6": _encoded(
        "colouring250",
        "graph_coloring",
        {"graph_mode": "gnd", "nodes": 250, "average_degree": 4.6, "colors": 3},
        (1, UNSAT, "4d97ef9d0840adc9b6b2edb025d20b52e58bbd13c40e2553146d6812b5d3278d"),
        (2, SAT, "2c426530e4ab92710207cadd16c5690c673c0a097e423a524ff7ed2c8a488db4"),
        (3, UNSAT, "ca87ffa937a2a7fc592e2f85ca8afcb88734d17b760cb8baa1dc026c53462ee3"),
        (4, SAT, "33a00a9a855f75f00c1ec54664da9ecdb33ee8d5830594d9aece648b2f00772f"),
        (5, UNSAT, "4724cfa2ea8a29b7c61de8ba65c31f746177254a06d3fc26f8fb5f2fc9d57ad5"),
        (6, UNSAT, "ca14035028494db3f5d644cee92b622fc278e97418899c696db8bb8ee3a5f18f"),
        (7, UNSAT, "de84e257ded9b124bc5dc6e8e70509a8352cee7066605f438aacf5518d8e2ac9"),
        (8, UNSAT, "1d55d3e8318d834e524e7e99de31d846a0c3470798cbda8ec001507a7c93158a"),
        (9, UNSAT, "d3f17697cb569159f4f19f14589aa0bc9da4a64a3b9b0ba7eafc38333f372efd"),
        (10, SAT, "98aa8875c4b7dc3e499e4cc74559c75346610173faf1e1fcf63927577768cd84"),
    ),
    "Clique of 6, 40 nodes, degree 12": _encoded(
        "clique",
        "clique",
        {"graph_mode": "gnd", "nodes": 40, "average_degree": 12, "target": 6},
        (1, UNSAT, "951bf23e97e2bfb874cfb3738e3d93f3b7cbd83f863a86e044d8fb3192d1b904"),
        (2, UNSAT, "d10a3a26ab14b4490d12b7c036035da596de4d938bb6b8686c878ee7c234bae2"),
        (3, SAT, "fa8f97c1b47acd0007150c0754516b134a83c9de2c224f84a25d1a2089b5ed34"),
        (4, UNSAT, "2b49a0d7729f52d490f68c9278ae5b9910f95683a8219b2461e2263f10490e3f"),
        (5, UNSAT, "b6c616b42a465253e16cf12dfd1fb76cc94c116f431cab7c5229386a806f73c7"),
        (6, UNSAT, "c7de453ce9cbb1223ab108c905ae576fde89dd34e9051cffdadfdd8e2f4e180c"),
        (7, UNSAT, "5a3b9f44c7b7a118ea5e13d7abb49bc673a5b9230f5777a61d2a3395a79bd6ef"),
        (8, UNSAT, "d7221bff4374cda22e3e98979a34610825c6fb0b639698b18a602417d1658aab"),
        (9, UNSAT, "eab79b5398f9e4521313dd985dab23dd2b2f277b03594cb4046611b74543373c"),
        (10, UNSAT, "d1b33c8c11fc4a28d0d442188cc48f2dbf63d8a4840c299f162e2baeaffcb887"),
    ),
    "Hamiltonian path, 14 nodes, degree 3": _encoded(
        "hamiltonian",
        "hamiltonian_path",
        {"graph_mode": "gnd", "nodes": 14, "average_degree": 3},
        (1, UNSAT, "5d9f2ffd0eca4ca595443edbdda928c99f77cbeb19c27117ef1c6b9fcbc8a759"),
        (2, SAT, "2595b90a4dc7ed06a21526fe259989158ab36663ca4af6bfe1a0275732103c19"),
        (3, UNSAT, "4aa917125acb450ab8fe10bef444f2299256af66db04cbbc3a76411247303753"),
        (4, UNSAT, "d4fdf0f0e0999aa1766cf0c21b8259b055ef14a9689d461e03ec3414c9ed06ca"),
        (5, SAT, "205f968acefb2433528a3d270dfaa7a30a7fe1363f3b5749fc46b02c471f30c7"),
        (6, UNSAT, "2b01767cfc7d28312c13a575c8d85d750ca930e288dfc43efdd1ff7a7a70a7a5"),
        (7, UNSAT, "31e875bd1711ee8ee607e63ffb91b20334dd545634d153dae6c577f106c75262"),
        (8, SAT, "04116c0ba1f6fedb26082ac613d555e89bd39837e23d8dad3a80044c7c777e9b"),
        (9, UNSAT, "4ccb85422b7a424eafe1b09a13fb29cda31df0bfdd19c09b27c1eed175e4cc74"),
        (10, SAT, "d298b2b362418c981bfcf0fe8513a06f1efce9601480bab1f47db83a0791fe32"),
    ),
}

# DPLL mostly runs into the time limit on the main set, so it has smaller formulas of its own.
SMALL_SET: dict[str, tuple[Entry, ...]] = {
    "Random 3-SAT, 100 variables, SAT": _satlib(
        "RND3SAT/uf100-430.tar.gz",
        ("uf100-01.cnf", SAT, "4dce3f79e17d1007f15347722b2f4efcc725dc744ea9d1cd3f8e4ed7a5c2aca7"),
        ("uf100-02.cnf", SAT, "53db26c6c50a6f589dd4d812297c3749a0a5c945c5501d91e6bb5b5f28cc8d22"),
        ("uf100-03.cnf", SAT, "c075a8cd439d61d2e262296789e2ad78893863fedafe2f77527904e2f25259d3"),
        ("uf100-04.cnf", SAT, "10aef984539d33dc8f6c2ccb1be489ac69f3dab9dc9f8f917143708e77eaefd4"),
        ("uf100-05.cnf", SAT, "1483a550f66e27022805d4dffde5d9f56d855f00223e49eaaf2c90aab45298f6"),
        ("uf100-06.cnf", SAT, "dd13867d1993aed637ce229777254beed813c09ce96cd365228b400702952499"),
        ("uf100-07.cnf", SAT, "5a48b1d009b489e7a319e9c71b2f2f0d0fe9bdc39ee9d23174b8d92cf2b1a67a"),
        ("uf100-08.cnf", SAT, "4d1145fa294f4778e5a055160709437e8c9ba3a4b261c875a4cbc82ea7b3dd13"),
        ("uf100-09.cnf", SAT, "e79157d0c45879ca0890cc62da697c30a226ab357340a178de157cce86aa095b"),
        ("uf100-010.cnf", SAT, "c9c12b9413f85ab07888b6280f1dc58d833e7e45aca3f09856bad59eb15291ef"),
    ),
    "Random 3-SAT, 100 variables, UNSAT": _satlib(
        "RND3SAT/uuf100-430.tar.gz",
        ("uuf100-01.cnf", UNSAT, "50cd804f4e34c0d601507ef9dd8d2098ddafb4b2de9b33232463779a94494988"),
        ("uuf100-02.cnf", UNSAT, "afe5fcefdb2298859ec7a5012690920f86fbb46c3593a2a6b659d5f3fa94b720"),
        ("uuf100-03.cnf", UNSAT, "80ad2d820c134e5cadb42637fb9b2b7983ce44b1eee236ad981f6fd5a0f6a309"),
        ("uuf100-04.cnf", UNSAT, "f79d91838421ecf5197ecae9f6e938ec26fbd958d346939329a4d9cc78851999"),
        ("uuf100-05.cnf", UNSAT, "24459b1fcb4bfeacb3537d93d996d3e9872420def91feb6b23daddf486e5fb02"),
        ("uuf100-06.cnf", UNSAT, "b36913bc25b21d5463077dfe8e06b50dc860f73dc9066acfa43ab4cbd901bae7"),
        ("uuf100-07.cnf", UNSAT, "a09bf79961dffa0dfb30080c97d2a7aed76367047a5f6bd4b53ca27a02a4516e"),
        ("uuf100-08.cnf", UNSAT, "0436358731329900e57bf116f6bf7292dc552d9a256c94d2e7ed2b0506b00be2"),
        ("uuf100-09.cnf", UNSAT, "1a7a0ffdec57006a982a4b29a1781f647de5abc4d5bf87d9c438262cc7b87390"),
        ("uuf100-010.cnf", UNSAT, "be1194776a48e5853ede5660824a6660417bcc94c80fabc53ab3ebaaace57929"),
    ),
    "Sudoku 9x9, 40% givens": _encoded(
        "sudoku9",
        "sudoku",
        {"source": "generated", "size": 9, "givens": 40},
        (1, SAT, "fb8f3c46b41a1c55ab16cfb850e53cbddb429ad333df49729de38984d8ee9a00"),
        (2, SAT, "2137557689e53fa96e2ee11c6ba6d08cd5446d293818b61481d349375a5f78fe"),
        (3, SAT, "849902817abfbd9d9a4c025884b3c35a88c845dc469398e831b7d3a7702878ef"),
        (4, SAT, "b0bb70a484a35f3a2429ae955c9790d4c36108a7295b44242aaec729d841076b"),
        (5, SAT, "838cda1e47997fa0054ac34459409779dd18217de7cf4df4f771c7ad35f8b229"),
        (6, SAT, "51a06c6ac1fafed1c523d548fbe7b8340a0f3af8fe08a7109cd03d0a1f665994"),
        (7, SAT, "82ea29d04d70696edfdd8f3d6c4c8146e7962a71288fa52a30c499713f55df2f"),
        (8, SAT, "aff18e7d0a44d06fc560253ed8b7b301f82e7a52a6844f74c94461841fded7c6"),
        (9, SAT, "a43e77ce7bc8622cec52fb53899ab19237d4fed5a09733ee7878d64186ecb42d"),
        (10, SAT, "b7f6bec529196b72e5793063d459c63b7e5c0fd0fcea1fde71b8ec4295ddd5bc"),
    ),
    "3-colouring, 100 nodes, degree 4.6": _encoded(
        "colouring100",
        "graph_coloring",
        {"graph_mode": "gnd", "nodes": 100, "average_degree": 4.6, "colors": 3},
        (1, UNSAT, "30871c0f122ec9cb75520e3e2e87f55197919df32e27cceff04f330710f0b737"),
        (2, SAT, "75ee3f0b89a8bf079b1c7df13668863076b12fddb8afec851378584ff200224e"),
        (3, UNSAT, "1eddf62bda903516e2434df75d3d98eb1b1a5578dd5724c05f1299318cac6fe2"),
        (4, UNSAT, "6f03ea991b989342eb3eaeb761863175a981191a3b3510536728ffbeac960898"),
        (5, SAT, "60cd4ee9690bfa99f52d1badafc28e0221bf96f75354237341b59eb91e90eca9"),
        (6, UNSAT, "7d6d52b22daa22f820a8dc4afc07b1ab57eba313520666638355727736ebbab8"),
        (7, UNSAT, "2c6b8b555faeecd91744ece13ce6416f34f16606fa1a9a768e70afa348b55632"),
        (8, SAT, "14bbe1e378a892f4fef0f0b2b600f0d7ee75184ffd1ad18991bd08a794291338"),
        (9, SAT, "d3bbc7c4bbe96b250eaa7352c36ef16cc0241da4f79fcb7b41b1c4ce5a9a23d2"),
        (10, SAT, "33a13527a6831f721d18f6ff6390a29d21b9a62718b88d0c973289b48113f54b"),
    ),
    "Clique of 6, 40 nodes, degree 12": MAIN_SET["Clique of 6, 40 nodes, degree 12"],
    "Hamiltonian path, 14 nodes, degree 3": MAIN_SET["Hamiltonian path, 14 nodes, degree 3"],
}

# Three formulas of each other size that the pilot times: family -> size -> formulas. The sizes are bigger, with two
# exceptions. The generator makes no Sudoku above 25x25, and that one often runs into the limit, so its other size is
# easier. DPLL has trouble with 100 nodes in 3-colouring, so there the other size is smaller.
OTHER_SIZES: dict[str, dict[str, tuple[Entry, ...]]] = {
    "Random 3-SAT, 200 variables": {
        "Random 3-SAT, 250 variables": _satlib(
            "RND3SAT/uf250-1065.tar.gz",
            ("uf250-01.cnf", SAT, "ab5d964bd9e9299bf749474d3dcc5ccf666cc963a101c484f6def958d910cbed"),
            ("uf250-02.cnf", SAT, "e06bc767c8853cfdbcd707aff011cab2bcbe07f81d00335599b899006bce1cb2"),
            ("uf250-03.cnf", SAT, "be0de840736e757efb400aca8bd39a672f6ac4b04f91060b7df5e15add7ed55d"),
        ),
    },
    "Sudoku 25x25, 40% givens": {
        "Sudoku 25x25, 50% givens": _encoded(
            "sudoku25g50",
            "sudoku",
            {"source": "generated", "size": 25, "givens": 50},
            (1, SAT, "5eaf8f0fd2c7b4d07cebe9eb34c75ef23b3259caebbfbcd854cc12cf017dfc7e"),
            (2, SAT, "badbcd784515113fcfffb4827a83ca170588fb879d8747c8eda2b806fa47d20d"),
            (3, SAT, "e31ee51ed8b249cc90f2574f15998032e596add4633cd7750445a9fdb759b87e"),
        ),
    },
    "3-colouring, 250 nodes, degree 4.6": {
        "3-colouring, 300 nodes, degree 4.6": _encoded(
            "colouring300",
            "graph_coloring",
            {"graph_mode": "gnd", "nodes": 300, "average_degree": 4.6, "colors": 3},
            (1, SAT, "b6bb4fa8ca5a720cbf9945aff765e0473087d3ec08b7057873034f4cc4d7790d"),
            (2, UNSAT, "8900eaecc4df3df85c8ed05e21d36353d864db984ef05908fb2f34256ec5646e"),
            (3, UNSAT, "c8c0724ffb7d7dafd439e7a904aab9655979319ce5ff696dd44837d32e918348"),
        ),
    },
    "Clique of 6, 40 nodes, degree 12": {
        "Clique of 6, 45 nodes, degree 12": _encoded(
            "clique45",
            "clique",
            {"graph_mode": "gnd", "nodes": 45, "average_degree": 12, "target": 6},
            (1, UNSAT, "f00079d93ba462a2b498a753b731c9e81f1f80a89775a2cbc1c6d39e1f3c0ca1"),
            (2, UNSAT, "85bc375cc0e260f30f3edec7a3dd1a072324cb0a0d2a8b3ba8ce165fa41537c5"),
            (3, UNSAT, "9ac746e298f3f103b48a66bcc67f02c0470c8efb436593d039e8f13c40c03584"),
        ),
    },
    "Hamiltonian path, 14 nodes, degree 3": {
        "Hamiltonian path, 16 nodes, degree 3": _encoded(
            "hamiltonian16",
            "hamiltonian_path",
            {"graph_mode": "gnd", "nodes": 16, "average_degree": 3},
            (1, UNSAT, "33ab148308b25b84c9d267eb446b07f2c5239d1759437157c24530335abdca8e"),
            (2, UNSAT, "b590e2866d028f873bab425d0bf6a1cea582716dd6600a5793c8f0a2834f7610"),
            (3, SAT, "bba148ba8bb79c41fcc222f4b9440efed21d9a2b789a86bc9b63f0305c14288b"),
        ),
    },
    "Sudoku 9x9, 40% givens": {
        "Sudoku 16x16, 50% givens": _encoded(
            "sudoku16",
            "sudoku",
            {"source": "generated", "size": 16, "givens": 50},
            (1, SAT, "0522de7b26c4672865a7d77585372f4946f2b9c5403c0d2e1d1f147b474ce497"),
            (2, SAT, "1b13e193b4d1a8204395e3985d450bb6a12a667f7e668c662994d6555a70092b"),
            (3, SAT, "36dbe8846ebb62134f8a90b0c599f1a658c8684cc769bd428cbe7ee24256943b"),
        ),
    },
    "3-colouring, 100 nodes, degree 4.6": {
        "3-colouring, 75 nodes, degree 4.6": _encoded(
            "colouring75",
            "graph_coloring",
            {"graph_mode": "gnd", "nodes": 75, "average_degree": 4.6, "colors": 3},
            (1, UNSAT, "1e2de0ebc2e05d4bf6373181d1bfb2985d6ab682ed08a0be04568baa000e72ed"),
            (2, UNSAT, "58317c94792037b1906f898d1837eda2e16091967d4cbf6384411af54eef04e0"),
            (3, SAT, "415d652f5c32d5795ed7d3facb80a898df0672294ee06b0f6c4f542feb0c126a"),
        ),
    },
}
