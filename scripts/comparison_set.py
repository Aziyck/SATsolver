"""
The comparison set: the formulas that scripts/compare_solvers.py runs.

MAIN_SET holds the eight families of docs/plans/solver-techniques.md, SMALL_SET
the formulas for DPLL, and OTHER_SIZES what the pilot tries beside them.

This list is fixed. The owner chose the time limit, the sizes and the numbers of
formulas on 2026-12-28, after the pilot and before the first pass mark run. So
nobody picks formulas after seeing the results: do not change it for a result.
No solver gets settings of its own for one family.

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


LIMIT_SECONDS = 120.0

# Copies of each formula, where it is not one: SATLIB has only 4 of the logistics formulas.
SHUFFLES = {"Logistics planning": 12}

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
        ("uf200-011.cnf", SAT, "e4f2819307b2dba825391c036dfd9579736423be098cb5d3f51daaf87d2741fb"),
        ("uf200-012.cnf", SAT, "791dad54399ae0ec1477455a12d6bafbbd92461ce6759896afc37526dce21f80"),
        ("uf200-013.cnf", SAT, "d75f17829659b3327aa1440e1669ca6c8e56fcad52f78bf12f2dd027da5d4453"),
        ("uf200-014.cnf", SAT, "e55427461856bec40e3e4ccbbdb21c30791b261081ef1df7617862d1d744edf6"),
        ("uf200-015.cnf", SAT, "8347347af90f1a634e525d8e204fa26410f473007e1d33c00ef2c6637c5b92f0"),
        ("uf200-016.cnf", SAT, "d09a50ca21e666c9ebe5ab1081adf4ac95c9dd8c151671e649b3b047a0153871"),
        ("uf200-017.cnf", SAT, "58b02683bcfc73ff3e6be9959353d9da09fa006249768d7f0993ba90fc612786"),
        ("uf200-018.cnf", SAT, "88401d067bfa5ce0c9986c4315e4e503047110dc0db952febf3f86eeb605e71c"),
        ("uf200-019.cnf", SAT, "a573440b4cc0b3807bd6ed729fa8f1c5c24db4605299945d7b76c4eeb4779db3"),
        ("uf200-020.cnf", SAT, "cdd0b56480ec44eb26802e3a7c87ef1b9e31a04c95c92fc2372e94846c57b91c"),
        ("uf200-021.cnf", SAT, "b60c4b58b1cdbf5bbc01ceef684a7114666e80ee9d14855a2123f2838a9399c3"),
        ("uf200-022.cnf", SAT, "ae2c50f9f7bd5e5e19e920c41e1900719c77293343de9807df6ca614383430b6"),
        ("uf200-023.cnf", SAT, "362d765fb6cf4bb189e66befe6e12ae2bc124e248d74087cdbf9e323b192927b"),
        ("uf200-024.cnf", SAT, "30fe11696b2140b6bab6b12fd33cf807acca8717c51e040ce49ac4fdba45703a"),
        ("uf200-025.cnf", SAT, "8a1b2a416988e0e5a41cb990dc51e14b90ca5a56c207060e6fbd508e752fafb8"),
        ("uf200-026.cnf", SAT, "2655bb13a0e4d3ecf6d40611bff85b74965d75dfc9a5c47bfba453b41730f4aa"),
        ("uf200-027.cnf", SAT, "4968aa7386b197c0e0cf1f601e64f6bd7f1763184cc8a755bb83b2d7a6e534f6"),
        ("uf200-028.cnf", SAT, "3274af887bdf43b7cd81d0150fe97f5489a5d5a90013afc2aa30e42062285324"),
        ("uf200-029.cnf", SAT, "320f7e6bf74420317bd049be078785a71c979ea6273bba1be3bd89300e384841"),
        ("uf200-030.cnf", SAT, "686c74a21ce2286b815d6904de140ea26a5b92014019ef60c038c3984e008a3c"),
        ("uf200-031.cnf", SAT, "339f4d7d08d333ef59a51c3e06a68c67a676bee302db1867bbc52fd6a2fb8968"),
        ("uf200-032.cnf", SAT, "f931fd6fbb4848904c0454766033ecc2a23ae828ce3dec34a52e603dda08be05"),
        ("uf200-033.cnf", SAT, "5cddc27046df13135e8942eb40d62609013672c10fe4f47ea71931b261d9b4a1"),
        ("uf200-034.cnf", SAT, "8f3894d8073c894a62606c306b542530ecf1ad2de0c1eefd6be82bcbd06f9c45"),
        ("uf200-035.cnf", SAT, "42aa3054eb0660566eb9b6e895d296b402d44d9cdb3ea9a4171a0da6a47534b0"),
        ("uf200-036.cnf", SAT, "8892b0b93117c240310256868673228f66455c26b4fde46f7d4a56bd65333c1d"),
        ("uf200-037.cnf", SAT, "220612dbbbf61e834ce24c3a58b721d49b79358fdbf99e3263c39514e4d93e72"),
        ("uf200-038.cnf", SAT, "b67cc89762b04e76be65b1158e90d9f9946ff6c1617df7062a88aa5739acd690"),
        ("uf200-039.cnf", SAT, "6ea59a80bb0ca72a17f532f0cdfec9b0edcfd223d897662604580a4042d906d1"),
        ("uf200-040.cnf", SAT, "55c12a396613416f734c1f4ba2d6155f65f15ed9c60cbfff4becbd22385eebc3"),
        ("uf200-041.cnf", SAT, "dddcd2d1d8492d4781c213fd87fb0ae5418b437191d4c495a043c0aa1859e749"),
        ("uf200-042.cnf", SAT, "49347b208aa71d4514edcf93829689406b313a560af83ee4dcd74dffd7bde057"),
        ("uf200-043.cnf", SAT, "9a59bfc7b44c4774fde19a6e0209b7ed7b2ab69c5a74315684405e6d295d8421"),
        ("uf200-044.cnf", SAT, "1d6c47c848106931d0951224cb5bc0000e409ea25a44ec4e014a81c4f4dddc2f"),
        ("uf200-045.cnf", SAT, "d9d2b06b950eaa3ba228a4eb3dd7fc02c1d8bf1a30913fd6b26f0a0a7692bdff"),
        ("uf200-046.cnf", SAT, "cb55bee01f41ec652e85821e80a61ed0ddf6a4ca55e025462c5e25c786ffb6c2"),
        ("uf200-047.cnf", SAT, "5158aa2766b75f4a248060c4a96da9226d22000ea996cc320578682a551e7053"),
        ("uf200-048.cnf", SAT, "04a149cce09df9be10c3627e8b3466f7ceed7e6ebe45a4fdd2a52bc1201c7ff9"),
        ("uf200-049.cnf", SAT, "b146c2be3a4fbd574cb9f20ba4e9170d297985121506d14321d45604b87ab851"),
        ("uf200-050.cnf", SAT, "246f256aae7d832bb576bc031e45891d231a4eda082e81d12888b76bb1841f47"),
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
        ("uuf150-011.cnf", UNSAT, "1b4ff66b4b8c15c366a3dc7de9d84f65d39d34e4857b0956e27f4a921a8f0f0b"),
        ("uuf150-012.cnf", UNSAT, "5e478966c5299b91a880b9f66028c5b46e46e4493b62718a879a7e9fd0bc8dfc"),
        ("uuf150-013.cnf", UNSAT, "aa0f4b043b2cefb3d56fa2580e633a8cc5fe3a5373949373325f5217d1038874"),
        ("uuf150-014.cnf", UNSAT, "b13dfa02fafc1679e461931c7561c3cc9fe7703a1f31a615405fda1c8b944e2c"),
        ("uuf150-015.cnf", UNSAT, "2ceb3cd7c8ec45cacc951d2a8239565bb84e7abf54297f4f75db892fe5583cf4"),
        ("uuf150-016.cnf", UNSAT, "22afa8eb69060a989aa4032a442a635c6f688c832260aa7c807e64295a19da44"),
        ("uuf150-017.cnf", UNSAT, "4306fbb2ca7ba2fb26cc867d08b2159cf6487bbb17714270c181ed9c08fc81d5"),
        ("uuf150-018.cnf", UNSAT, "056b7cbb9347349a57ea0a57c1036f19b1eecd184d34aa647bce0ce5ebd0743a"),
        ("uuf150-019.cnf", UNSAT, "0c03fb4c2e9d55a4af0d2f6eb1a505d78e3556fb5a5d1574f6596e9d342c4ba3"),
        ("uuf150-020.cnf", UNSAT, "bf30ad62891b2e1c2cf4f824b05aa8150884e96a9c8d57d454ff901fb822e96a"),
        ("uuf150-021.cnf", UNSAT, "862ae43e716897e2a784ceaa3b7bc5cd35166c041dff1bb5325a09ef85bcae80"),
        ("uuf150-022.cnf", UNSAT, "b12a7d3f311998b7e0df1aaa5669999c3af8ed289915284a9d087d8544a9c144"),
        ("uuf150-023.cnf", UNSAT, "03417c4ab5cf4cf7c8e058def7a7651733e2ca7a5ca2015ff398fdf6997bcbaf"),
        ("uuf150-024.cnf", UNSAT, "438c17a71e4beff3422d1637166eaf16c7d17c345381a1bead2660e11b9aae78"),
        ("uuf150-025.cnf", UNSAT, "dee2b95e14034b1da4ad5847e0ef0c2f154f95fe9810a0da14f47ae3a3673ebb"),
        ("uuf150-026.cnf", UNSAT, "c1c5979e4938a153ed0424b51d3d735cd43657699e213744565a29e26ad79c26"),
        ("uuf150-027.cnf", UNSAT, "38859ea2c581074c255074ce4c20ee076f4f03dee79a972de9d0977c916e2b54"),
        ("uuf150-028.cnf", UNSAT, "3465c11b906eb0e64a1c8d032a3adee26ed07c8a50dff8cf7b58c066071ce013"),
        ("uuf150-029.cnf", UNSAT, "3d387c0cae82e8b79107f0503c14cb3a1e704a3a56fa8300e22b9729d88bad44"),
        ("uuf150-030.cnf", UNSAT, "73d0861ee5df72a7374db76ba7512382e85c37097bdf3690dc3d66fb0fe525ef"),
        ("uuf150-031.cnf", UNSAT, "46da2e0b961ed1d683819758256b24db94ca80d6be296bd1b8b6854413577c67"),
        ("uuf150-032.cnf", UNSAT, "b9c40975ea1bf740c94018c2f4d4dcb7d4b191953830a958889743348bc4f3a9"),
        ("uuf150-033.cnf", UNSAT, "3be3d264667a6c90568db059d7af2a41c384f5a06750e4770189a4d23fe2c266"),
        ("uuf150-034.cnf", UNSAT, "76a7b1257c10df205108096e49d3a2fdbd337640bb1fbf97182caa7edd555ede"),
        ("uuf150-035.cnf", UNSAT, "b200904eae6621de87b50231932f910c65e3f8ae5d14a729915d1439a0abf01e"),
        ("uuf150-036.cnf", UNSAT, "33d394566d72ade397edb0d1ad415fa6963484be5f4e2260ccd449148aac8078"),
        ("uuf150-037.cnf", UNSAT, "bb684b5d25bc9a1df5ec97c8e46f2e5861c7c42058f6b42e60dd31485be63e3c"),
        ("uuf150-038.cnf", UNSAT, "ad075cc312f3a27d37785b964f91c79728bdc405a96f21a64c14e693f32df6f9"),
        ("uuf150-039.cnf", UNSAT, "e86ebba34e944448763b23f70196af39b9f09d52c51580966a89aac203372af9"),
        ("uuf150-040.cnf", UNSAT, "d0e55b7f9a3bcd687ddeda18427266418e4f1a2ca3c57c3845dc6ddce18b14b7"),
        ("uuf150-041.cnf", UNSAT, "2a02487a88f49319cf73f11551d62dba9b93424a0d35a77ff022d67df32d99d4"),
        ("uuf150-042.cnf", UNSAT, "c45c223a96350487bf93bfac1ea6cb42a19625fbb55358db07466687a047f6fc"),
        ("uuf150-043.cnf", UNSAT, "aa86b1450f4578fe41eb49a93494eb08d97504291f9a5e09c8318428155fd8cb"),
        ("uuf150-044.cnf", UNSAT, "0444e199f5a96921e7f6bafbc1cc2b274b97adfcfe54e350a0a630215bf6121c"),
        ("uuf150-045.cnf", UNSAT, "62ea23a34b43c71238bf615209c2c67fd64f7e9aed8ed7362686786329b83ec6"),
        ("uuf150-046.cnf", UNSAT, "6a6da7547d212813f8faf9c9aec7f3130e76f6d2c2b1cd195bde2a2da191a785"),
        ("uuf150-047.cnf", UNSAT, "ab71209f6f06993f76eb6e0e5fc59dee4ad7305de648e8c011501dcc84c581c8"),
        ("uuf150-048.cnf", UNSAT, "92d1a6a6bc54b1f4dd392317d3befa37515ed62d46e3d9655d020f9636fbd431"),
        ("uuf150-049.cnf", UNSAT, "68ba288b95124996b040714dffaca50c75ab205e4e159afd3314225dcb9b0746"),
        ("uuf150-050.cnf", UNSAT, "6a3d2a4f493eb69a1b41261b505db68941adb9405193e0bc84cb4a2d3fdd615e"),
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
        ("flat200-11.cnf", SAT, "8568c1d759fb2d5ec730e90ba835c5f1bb6195dbd3b257628a346bccfed5d668"),
        ("flat200-12.cnf", SAT, "632ee488a9b78a33bf8d118f67828ba6005e4cade189fa25cd5eb5814723e41f"),
        ("flat200-13.cnf", SAT, "d250cc006a71d3d2375aeb13d5b3183fb0f04cebfc8f6b9b48368680a4f5f8b6"),
        ("flat200-14.cnf", SAT, "a4d30268a960117625694153a03ff65f61d4eb4233a0658df92e2cb4d1443e49"),
        ("flat200-15.cnf", SAT, "b6cde8371152822f30578ab59057f53a1d2fb3a5cd78f09cefc695ce4be7a4a3"),
        ("flat200-16.cnf", SAT, "8207c8fd783fb0f13713ad936e6e53a4bb38ba1c80658f4547a1e90dea2984b8"),
        ("flat200-17.cnf", SAT, "5c3eb62c815a216caa892d9c9081d2f70248ca26a202282b9a7f3dceeee9d490"),
        ("flat200-18.cnf", SAT, "018734f24133203423a053c6bc2c3966bd7f8cbb70e9318a5925141ef4786170"),
        ("flat200-19.cnf", SAT, "0a0baa6aef565c16bbc5af36196cd3992ab8e19281b7ec910483e588eec5ff8d"),
        ("flat200-20.cnf", SAT, "f299c55bda5a0f661fe5b4e1ef103c67ace26c05c583e1c5d3efd1fd6f5047a7"),
        ("flat200-21.cnf", SAT, "45b0e2a00a5dc80150944e72fcbd67dbf45ae68c763bccb7369860a417dc349e"),
        ("flat200-22.cnf", SAT, "8daad8a6f6dbc7e976137940296e2bd8cfadd7b09184bed9a8d29c1887d41a64"),
        ("flat200-23.cnf", SAT, "0d963c4fd4038068c0bbb0667430b479ea896e6f6401a144f362ca899bdf2a29"),
        ("flat200-24.cnf", SAT, "ee121266ab0dc6135c0d9a40bee38e8a5e2163ead3674584fd26e16557685c87"),
        ("flat200-25.cnf", SAT, "a2689d32276e1740728bac99dbf4f0e9f6ce6851016fed3ef1bc8bbe8db2fc12"),
        ("flat200-26.cnf", SAT, "79669b9d3e68fe4fcdf3fc01f311168d480e392d14235b1134ac13869cfb0f3e"),
        ("flat200-27.cnf", SAT, "56b1199d7c06d1591fb031d1b67d709a4f25d3e67e4eeefb0b279392361a59bd"),
        ("flat200-28.cnf", SAT, "1262de833e7caf1d9e26446263662944d4bb95775c444dcd472f4326f8d1af6a"),
        ("flat200-29.cnf", SAT, "dcf0ef0a3dc5cf05db376f33f9c1eb4052b9cfc22a555958c352344045d56a0f"),
        ("flat200-30.cnf", SAT, "4c55caede059b48235c5d200764cd70cb271e55d5b4637fc9c8906ee673db1d1"),
        ("flat200-31.cnf", SAT, "7ec76a3b5e5b2b3c6f7ded670864a6f50028bffc65a465f9dec8ee70d3b8dff6"),
        ("flat200-32.cnf", SAT, "22becb6e06cd4bdb8489f0e68badd809351c3f82112fc54bba2e9b964a7d75e4"),
        ("flat200-33.cnf", SAT, "df5566317f501cb860e8439be40806390aae904fd8e724c7500e9f6b50d16584"),
        ("flat200-34.cnf", SAT, "b06c52f9891859f15fe3523656bdf63e4f99a546fc3f3f66bc9210a49ad936b0"),
        ("flat200-35.cnf", SAT, "397829a1611f09d28a653531f0c513408310ca4eefdf92dbb2cf4a204af6a0dc"),
        ("flat200-36.cnf", SAT, "fd88c3e7805ca40552bfb27ce554bd854347c5b5ee90ca12d30189e5451d6cc0"),
        ("flat200-37.cnf", SAT, "984573a558e8b0222e60ff938a57c83ded9a4ebeb9012fa9882bdd4782a5240e"),
        ("flat200-38.cnf", SAT, "3e3c7c26b9b00c2cc017f6d2fd57f23c2f792a0777256021e3ce3cf5072c766a"),
        ("flat200-39.cnf", SAT, "a46e9c6e4d167aa1a4dc40f14e674fa9bb04464a8ab3a82458ab4fcd9eb570b4"),
        ("flat200-40.cnf", SAT, "2bbfdd2d7a69b3d1f723c958c4e7a959cb180e9382fdd5207660a9d3f905177f"),
        ("flat200-41.cnf", SAT, "bec61583e396cb2a6cef606fc6744d0cd78c6c35f264621ff841cd9a8ecff118"),
        ("flat200-42.cnf", SAT, "a153fd9e1ffc320487dff1d259595e49c91aaa2bc35625f32732804df406debd"),
        ("flat200-43.cnf", SAT, "fecc496857b7db304b2d088f2654c15952c61a53bfe26d93d7daba2bef37c5a8"),
        ("flat200-44.cnf", SAT, "ca249a7f77b1079e41c49889605744a80f4e854a20889a2410278f2e8a841677"),
        ("flat200-45.cnf", SAT, "0a804ced84ddd1626234b27d6e85f3a6cda18e3ad23a43de7a7b6ef1bb9bf797"),
        ("flat200-46.cnf", SAT, "1db5a32f824cdf77502f8f931c1282b73150d8991582fae69caae8f46c7b7bc3"),
        ("flat200-47.cnf", SAT, "1822f875af5c293785206534e89eff8191bee42a6ec9512df93fc1d6ed63e03d"),
        ("flat200-48.cnf", SAT, "f471589e0a004fa7ca93e4feafa5fc1d47c5137a59972ae7974ddbe097dd38db"),
        ("flat200-49.cnf", SAT, "90333450720c42b2d994b9cd3e27a78d51cfdd9812b12d4666a296eba618d8dd"),
        ("flat200-50.cnf", SAT, "6e864ee709a95817c1e053f58ce571732425accce6088fb4654a722452ff6da9"),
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
        (11, SAT, "5a6e3adab0d63b0cef9ac02276f1f17afa7b05cddb323f0e036c16de0cdf7d4f"),
        (12, SAT, "6fc4db73f2ba4b3d93fdc030a7e769233d27bdc6240653c8173fd50a363a2705"),
        (13, UNSAT, "972d4432b7ea35f6fbeeaff8037ded64f094cd1c71efb0ceb4c8ac81c67402a6"),
        (14, UNSAT, "52ea1d8540616de3499623b859a19c9427939af389e0bb5e77bd6e712d310cdb"),
        (15, UNSAT, "8dc99a0b15f5f9c7eff8809eb2ee416b33b7f97fe6cc6c790b32256628f9aaf6"),
        (16, UNSAT, "8e6c0e9a777345d223e80f71554cb8d2b67a4f2764bca975cb4eceddae7f2ecf"),
        (17, SAT, "5b0017cff8edacc9b9d58ac5ad1f94bcf635919792ab782f5e88c3f55d000d33"),
        (18, UNSAT, "5f3851ec897887b9a0629a4778cf021c247b6e3d92a240b23c9ed8bc3ad61d57"),
        (19, SAT, "321d403b293fe80772a4f75faf8c00314442ede6c9f6a700633671a9993ca7bb"),
        (20, UNSAT, "0aa4f36fb654a75f73a912555dcccb5e16c128bbd1b155da763d896c93342272"),
        (21, UNSAT, "baea4210810c3d382042b8f5c367268e7ce0a6f45ecfdcbd129158c1d54eb62f"),
        (22, UNSAT, "0443898bb83f44719010d7c9204b8ff7e4c19c49f3a2f45f88d6a30649b5afec"),
        (23, UNSAT, "9634055b79f71de4e07b917a0da27a0eeda885f7b6340213b03794e151b45122"),
        (24, SAT, "955c3b426c05d0a1a34fa503c05e5118ab0347271b7d2f792e15f56dc9dbd52f"),
        (25, UNSAT, "3cb84c13c893929faefb1f31cb543e9f590ebe62127a6476d4815c145cf83dee"),
        (26, UNSAT, "6c37fdfc7b0ced0bc77b63105aa4d6cf591e2954ed0aa8c9749760ad3bc491c9"),
        (27, UNSAT, "c5c93ad62f948b6c64143a7b445499a8b01746b7090fbbdb58d5c0346fcda7db"),
        (28, SAT, "bb52d856c5ed09959008c508eeac068c1fbcdba33d9785f7e6a7465d5f7c8953"),
        (29, UNSAT, "841bed79fabca736e479d0e564f5006c23a9b7d24b5be42a7123fd3685ac2184"),
        (30, SAT, "7ed1feb9b74e7512745654d30eb25beca6a9e343a4cf5c26c8a4f471f8ab15c2"),
        (31, SAT, "87dfc4b87980af11227722e94718b55c75c94ff2d9577e26d6c86e9c859ff6e0"),
        (32, UNSAT, "5be4c63c4a237c1de9c8c17422828bfd1ccdac6d7a95b6cf6d40f74bd44baf80"),
        (33, UNSAT, "5c8e9f5d7683368030c519452fdd61d0f634c2f0a5bbcfea57938f899b60c94d"),
        (34, UNSAT, "c1efa9f8abd8cdb56f073eadaf3b03b6bd9599aa350aadab1cef924c878a3497"),
        (35, SAT, "c180696bad3147bce1a39d3c073aed0b76542d8426eeae2e60c35ca4b42bfa58"),
        (36, SAT, "f97efa7df938234922a169f46851da5a07617dc91df568ce96e21ceec2abd7f1"),
        (37, SAT, "896581538876cac1377cfc99c2babeda3a7f9cc9c0d587bc9a08d4de63a8ffb4"),
        (38, UNSAT, "4dde35eb50d040ba040ab0e403058947826e19cf5a3909583e67191ab5bba2b3"),
        (39, UNSAT, "0cd1e7d40283c1f8b52828e653d8f9f84adaae04a45c71c71d0935ddd041b8f5"),
        (40, UNSAT, "66d24d6a6606ff902a229faf9cc941201027587447168ff9e556907a39b3caee"),
        (41, UNSAT, "7bfdbb4ee08d3ed2d3e16dabcba88040d0e8d24ce6d6af7971e1bfdffc30897e"),
        (42, SAT, "a607be0fd8c16dd7afce030ca8a2a38cdd8a4f400b92def5561f8fe064334ca0"),
        (43, UNSAT, "efbb3eb1d715e3ffe64815fedbf8e7e655741152218576de6143bf4e401b16bc"),
        (44, SAT, "3b139d7b406358a067be5d5ef3f60fa983ab04b4a7fd76f7cc7b86d457af0e81"),
        (45, UNSAT, "830f38bef8fbef04e6d28d7c011f43d4081e44bb709b5ada1810811850fd10ff"),
        (46, SAT, "30d5639191decfa63cf2c06189e89ecb1c652a0ecde71c8a225d463fc355dea6"),
        (47, UNSAT, "41f7fe45fb8f79a169aac6780ee10718888fc1b3ee88c14b73d0d1c1ad155c1e"),
        (48, SAT, "80abf501800096b08c023355e9d6caddc27f60f7ee80a47fc89b45cf2e696051"),
        (49, UNSAT, "e0dffdde5a9958928c1e36d49ddd5dca29a4719b30ab2a20a8652c0bcec27029"),
        (50, SAT, "daa069e94b1e475c3880af5c854596660ec28bf32a1056eff4b8aca2641e673f"),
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
        (11, UNSAT, "1cb0884387afd401f1a6b0da5d9a22fcc7a5fa33dd7ad686b4bdadb26ab43a13"),
        (12, UNSAT, "60e0e51a7cf2ebb97377e0d086a626536cf9f1cd8d1a8ec3f52cc54d2727c2d8"),
        (13, UNSAT, "062b36e9f170d1343dfac092b61599eb4edf63c29dec519b9112d97d2cfb772e"),
        (14, UNSAT, "4bae125412f30358b7d994e77e57322375c50b45f9b7041af2761628528cd622"),
        (15, UNSAT, "acf33322f5ac300efb49bee156476bdbd78adb4c5719c75b43e0914071e40674"),
        (16, UNSAT, "0e1c71029045a937f581d23d7495672a8114e083e4f5af495a7c0e2fc1385e13"),
        (17, UNSAT, "6d4f46dd002f84d06987ed3d0b33afb0302379544553252578b2f716cf78c5dd"),
        (18, UNSAT, "134a32533a0cc9a6e09b334732c689d78cad5ea1bd8041c290126e8084a81eeb"),
        (19, UNSAT, "3c6fd0d4bb9fc2803cea434c07808de4e88e5a7c0153c0251061194ba03377cd"),
        (20, UNSAT, "a582a12284338e36b39a7bdf1514d1d5ad74456c0c6f8334303b8d4a382ec2c8"),
        (21, UNSAT, "b9476a4cd2a3ea4b0e5f6f80b47983ad962b01931def4e21aeb53179ecde7af9"),
        (22, UNSAT, "6dce1169331bab69f5a8390cba34203460000de7dfb8bc87d3aeed0aaa73582d"),
        (23, UNSAT, "85feddc25fa840d0ecc2a45b8f33a9afa1ba6a8caaf4815297b69dcededf4db2"),
        (24, UNSAT, "3a4e07047a2f310fa12915dc3a521fee484c9b9a9c841b3be681100bee62634d"),
        (25, UNSAT, "965425c51f66903d07fc885235335fa8a2f9d649829f0960ae9fa68f891c7e42"),
        (26, UNSAT, "52ba86a0943596c411267d04f4544c1fea74d733d4cf07d0fb98714726d2c1fe"),
        (27, UNSAT, "6bafdc979be25bfa17f1bda7d803fa6edd3b41c2501c8e49835ca60d6a5f6f69"),
        (28, UNSAT, "047532d4b6e54596192d404e0372330036198d9a48f5c710f8a1c1e0c902bcb4"),
        (29, UNSAT, "83b3b7cdbf565fa14bca18717fab4c3cd4fe13e5198abe0a2bd2cd9fd3e96da6"),
        (30, UNSAT, "51606e68b097cb5241b558b4db2d71591a3410e16cdeb3f595f1365a2abcf3ab"),
        (31, UNSAT, "8f5199e7f994577625b1a7c69fecc84681ed8a1d4a6240064ebbef32cb82f6fc"),
        (32, UNSAT, "f1250e173a9f261b0d6739183748dd9ce2824378a49bcdf4d733327a94b55657"),
        (33, UNSAT, "798bb4f359333b60a2789cb781ebb6b01016e21d14aaf20b370018e49a97d178"),
        (34, SAT, "b8a212a83806c61dc91e4936dbd3ce35e9b42e9d2286e7a88cec9e1305449c6c"),
        (35, UNSAT, "48e366bb8105be47f3ad8b27a361b13a31e938579ff51b0444aa979e3f41591b"),
        (36, UNSAT, "d2c90bc4ff2643f5757711df537401239d255a6567591e42aefee7c8976550b6"),
        (37, UNSAT, "bbad53cdb8a4bf00682058ee17f073bb391e25fb8c9bf366fd93a0b96f210c61"),
        (38, UNSAT, "0ccf27d5434b3452fb709eba58da6e9eadf49b32e081cd281e5eb7d790835d13"),
        (39, UNSAT, "4b12d34f1293a33cbb2a7719b80fc4b4d326a60ccbd6812b22bb723013faeec0"),
        (40, UNSAT, "cd8243accf3f7b2268406ed664a8289ef509c1f78caad19f0b68a9e71787695d"),
        (41, UNSAT, "89c854a31ce516998d0af872de6a2fad7e32d9392431aa7c01ca4c70c5a52841"),
        (42, UNSAT, "147cfdd1546c692e6590e6ba021a52b66cc5b4f712b3557e8c544e453721c7ca"),
        (43, UNSAT, "a1b9fbc35af75601aa4df9a33306653b53d9fa216b96f2880b5c68398f8bb8b2"),
        (44, UNSAT, "0b3571a4ff2a972db593891dd6f9cf897926d426c5961cbea39b53d18696a253"),
        (45, UNSAT, "535e53be94171a9e5dcb55c428da1e35bd1bf2f1a3d30cf74f1da1f06d25d6b4"),
        (46, UNSAT, "0e43213798aa653b854d738e1c2d623160573be486b8c6dcfd2e2c763f647e80"),
        (47, UNSAT, "e5b1e7c7eb9b33da03e74aeed072efaf5c8c53bfedbb27813d13a3835279d086"),
        (48, UNSAT, "95fdfa2db6cb066774e677faef3a46a4f71082e14e7f58031a099e654e36a333"),
        (49, UNSAT, "c1ef5e2107c2fe1adaa66484d59518756d06bee76016ca890018104f3a7d2db4"),
        (50, UNSAT, "fad06055b92de229dc0bc95cd65a1366850adbbf6f0e6773b0ec3dc9b6f265f2"),
    ),
    "Hamiltonian path, 25 nodes, degree 4.5": _encoded(
        "hamiltonian25",
        "hamiltonian_path",
        {"graph_mode": "gnd", "nodes": 25, "average_degree": 4.5},
        (1, UNSAT, "26cf38e6453cf4b413fb70a954fc84ba999841a91e1191e582def7fdc00d5e3e"),
        (2, SAT, "ca57b4d749ee9f2fb984c6a9c55748c3fe0afbe391a39ecffb712ea643537ecf"),
        (3, SAT, "88b9479d40d615a59a0e0cc496e6af9902ed79e92682df177209a194961c21f9"),
        (4, SAT, "0766eb74080246553d40c18f29034c13540b79b008948332dcc39a3d0fa7aabb"),
        (5, SAT, "cb5c898899de2036ec573322f75cb4d9130607577b1093c80faf801706665c56"),
        (6, SAT, "1613e9dbf3f711cbd0a768ac01884225cb5dcbc1be6ee7386dad65fd4fd67091"),
        (7, SAT, "24ce49b27a2afad2afec40368cbe92b9379439bc9e8116c752e9cbf2309d15e8"),
        (8, SAT, "3d8ede3b87c54fc118434460b2400525d445b112bb7faaffd32af8234ea9f89d"),
        (9, SAT, "f8b00df2a90ad67c4c6ce65babedada506278f63895d241a866724e48ec94b75"),
        (10, UNSAT, "2634055eacd05e1bf88a41f0ea21af2336843e26f873203cfa568d3724d8c47a"),
        (11, SAT, "c5688a38b799ba7c928319fa8d20c25cc77374dfb7449c9660804fb4505fbb74"),
        (12, SAT, "f1bbdd4bd0018d74026d1dacd50235ff15dea6270f4992996f273f1f24abc619"),
        (13, SAT, "f255f2677eb518868b07cb25a498d269e9690cf81a9f94d8d855eb74ca21551c"),
        (14, SAT, "3475adb52840d2a15c6280bfda233b50a13d28084f9b12cb6dee13e7b0db0ce1"),
        (15, SAT, "e7204b2dfd9be62ac56ed316154477522caf10f1bc62f7f9ecaa898de374402b"),
        (16, SAT, "f735bf9cb8a385af0a2e2ad84cbfa909272cb9880ddf6d43af3454e5d58eb1bc"),
        (17, SAT, "1ba6f75be598596e904c5ae617ba04ca9e2c56ffdb36ff962d92ef2808947f6e"),
        (18, SAT, "0ae69abf5db5dff109f7a534e842dfcf7868f952a23fabe69d4bd063efc3b7fe"),
        (19, SAT, "c852f10db9a7c69791782f60d858d138a5f479cba0e18605932c5252359efc1c"),
        (20, SAT, "2cd736edf712f3e16e789d09db854154e3ddc09b60b35c387a14069f6f6812f5"),
        (21, UNSAT, "ee2dab71003dcfc29affb4e0c3001685e48e7acba3edfec98b4f8796e09af415"),
        (22, SAT, "38e6224ac4f6c8c25e43a80fcdf75c77d28acd306dea66440f119a75845361e4"),
        (23, SAT, "625a4b578228caca82fc41996c9b6f69a917f5c2a1cdd5b75d508206d429e8aa"),
        (24, SAT, "85f90510dba7b6931bbf0986618b4167c95f2b383f5706310c1c8bc32f8d3ea5"),
        (25, SAT, "af8df125ffc68006e2595d250d9a80e210fc418d8011984731892aac83d1e688"),
        (26, SAT, "895d50481ffcfb10fdfc305185915c20d145a0e3b7778ec9efa927565d83827d"),
        (27, UNSAT, "8521aee65accaea6db16540b339f6dca234e8023894a015277084345e32ab795"),
        (28, SAT, "b3239eaf289967c4f25f509a7d7e37c436c010d96c59c44ad7f914cfa775d65d"),
        (29, SAT, "cf840cd203863881e437b00fd90243f7571e562204194f3addfb8fec8562e978"),
        (30, SAT, "38e757a16d6e54ef59e41ad696c27b974492f632535859543e849d73d25274ab"),
        (31, SAT, "d1deeea6827e23e0171b9dd3881d2d2b9505c1ee8f76edaf4cb421e257b25b0d"),
        (32, UNSAT, "9c22ea44086662f03e1bf766e099662a194a20a5354f131774f500a6083c1b3a"),
        (33, SAT, "1b4a5cb47a74cf2f74793abbc7b30af5f04bbd0ed6e45d539c3e9319a5127709"),
        (34, SAT, "d84348cc13849417be7122f6ae4124021fdb58b128ee1854f45d6e112ce8413b"),
        (35, SAT, "f46be3363f2aa4f86014cde982dd2c60f30c2a401e7ee4956589fdfd1a9f0bff"),
        (36, SAT, "0b437bb99e3d9effd8d72cf15ae82a70d095141cdc7af7401a81ac1b0faea42f"),
        (37, UNSAT, "7f99d4e9a43d987cdb83115f46354b16f592ace5cc3d018e34f9e33e27c3a19b"),
        (38, SAT, "1a7b98070af0669043fe92ab93bf7d09e92cd3fc51a59a316353a65f05c5f822"),
        (39, SAT, "12e4ef0576c3a113c013dbe8856d02cb91b72d993b446ca5d397348390b4a2f9"),
        (40, SAT, "a34e1c1dff91240098e67d0a960a1b6b163cb6453505b33d43ec1ce3d9cce218"),
        (41, UNSAT, "0f1d734da719cb67bfe1e4ac0085f5ddbeee357faa94da8ddb150997f5ccf7b8"),
        (42, SAT, "8c172877f1796ea65f11ddc886b18d449d7191886cf8a5fb7143b70436190162"),
        (43, SAT, "8761436c2e70a31b91ccd9ec6b0cc02c98ff92f887ddabb9d7def7a5a33bcf61"),
        (44, SAT, "704b76acc3ff19a2ed8b42739d28f7864b560af9725bc7bd86bfe97b9fd12fde"),
        (45, UNSAT, "3895d1f364991ba61b7cab0ab3782e2a148a90c70dadd46127922c7b9ca7f474"),
        (46, SAT, "0c5d99050c8e696c936fbeddd70298ca3fb0488747b4a5923e19e1af52bcf90b"),
        (47, SAT, "5cb9acfa46339c93d02e72f176038450d96214fd2038c9c868d50dfebf69e5e2"),
        (48, SAT, "f31f6db168bba4eb6ddc9aa1621a6a6e10be4499ffc8675cf494a928a9a16f15"),
        (49, SAT, "5227ad81801f81a81e744a76e4fba46f435afefc99b5d871d4fc81c18f64db35"),
        (50, UNSAT, "c1f71e7b52ccf64c4026e866b84d4b094e40a57fb8f8e2be4a6c13cac93cff7f"),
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
    "Sudoku 16x16, 50% givens": _encoded(
        "sudoku16",
        "sudoku",
        {"source": "generated", "size": 16, "givens": 50},
        (1, SAT, "0522de7b26c4672865a7d77585372f4946f2b9c5403c0d2e1d1f147b474ce497"),
        (2, SAT, "1b13e193b4d1a8204395e3985d450bb6a12a667f7e668c662994d6555a70092b"),
        (3, SAT, "36dbe8846ebb62134f8a90b0c599f1a658c8684cc769bd428cbe7ee24256943b"),
        (4, SAT, "6dd6f2f53d2cf334da82f8cf15b7e9878a0dc0cf1eb3f3e1a01b8b3084b62487"),
        (5, SAT, "844e1cdb2c318faa899e83592097cbb97c0d516822bcd092a5b51c99fc66c244"),
        (6, SAT, "a2b2481dda7a368fe8767604450fe71d7f4ac4a75ca7b29eb7ae8dd9d683cb18"),
        (7, SAT, "a9a9733e72ece6481f4404cd32b33a75744275a8c8733862f70c2fd65e7755c9"),
        (8, SAT, "af7cd9041ff9e885009c3fc0a9eab6351d1907f6019921c82a4ef6e9e4c5d8bc"),
        (9, SAT, "500cb215ec656aa5b4a69e14385b86ab674f36c2e908533de867682ac9af3a4f"),
        (10, SAT, "30be733b959396f4b16de036ebe31c03972b4c74c5931d73e88b247d40495fbe"),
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
    "Clique of 6, 40 nodes, degree 12": MAIN_SET["Clique of 6, 40 nodes, degree 12"][:10],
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

# What the pilot times beside the list, three formulas each: family -> size -> formulas. Four sizes are bigger and four are
# easier. Sudoku 25x25 has an easier one because the generator makes no bigger grid. 3-colouring for DPLL has one because
# 100 nodes was the slowest family of the small set. Two are the first choice of the list, which was too easy: Sudoku 9x9 for
# DPLL, and Hamiltonian path with 14 nodes for CDCL.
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
    "Hamiltonian path, 25 nodes, degree 4.5": {"Hamiltonian path, 14 nodes, degree 3": SMALL_SET["Hamiltonian path, 14 nodes, degree 3"][:3]},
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
    "Sudoku 16x16, 50% givens": {
        "Sudoku 9x9, 40% givens": _encoded(
            "sudoku9",
            "sudoku",
            {"source": "generated", "size": 9, "givens": 40},
            (1, SAT, "fb8f3c46b41a1c55ab16cfb850e53cbddb429ad333df49729de38984d8ee9a00"),
            (2, SAT, "2137557689e53fa96e2ee11c6ba6d08cd5446d293818b61481d349375a5f78fe"),
            (3, SAT, "849902817abfbd9d9a4c025884b3c35a88c845dc469398e831b7d3a7702878ef"),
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


def _queens(size: int, sha256: str) -> dict[str, tuple[Entry, ...]]:
    return {f"N-Queens {size}": (Entry(f"queens{size}", Encoded("n_queens", {"size": size}), SAT, sha256),)}


_QUEENS_40_60 = {
    **_queens(40, "a580649af0ebc27ddf5dd5f98aae4fa72b2e77aa5fd5d613b2e5ae81d564f748"),
    **_queens(60, "ec02668b71d39023b8325519b5638446003fb2854c86800f2f355abe4da20b3d"),
}
# Beside the families, for the mark run of the simplify settings: sizes that the solver finishes. The formula has no
# random part, and a technique can pass on the families and be many times slower here (SOLT-9).
QUEENS_SET: dict[str, dict[str, tuple[Entry, ...]]] = {
    "cdcl": _QUEENS_40_60,
    "dpll": {
        **_queens(16, "90de15904ef7aaed046c4fd88d8a6d9a72dff090c6ff353a7263ed2252d8703d"),
        **_queens(20, "b0005b0392f589fdfcb1289b4d3b56f04ba7af23e1ce4316deabb2da08bd3e4e"),
    },
    "walksat": _QUEENS_40_60,
    "probsat": _QUEENS_40_60,
}
