# Design D testnet-10 run: node evidence

Artifact sha256 `98647e8c27593888803510a7b32d57f14fb1aaff86bb02fba3fb0defc4ba513d`. Node at start: 2.1.0 testnet-10, synced True, virtual DAA 648760476.

## Accepted transactions

| step | txid | inputs | size | compute | transient (norm) | storage | fee KAS | min fee KAS | accepted in block DAA | confirmations (DAA) when checked |
|---|---|---|---|---|---|---|---|---|---|---|
| main/S-A genesis | `845bb7814038a76cc17cf75e0f27ccde9f21db779230fbcce28272a8b4e80a32` | 1 | 45365 | 59135 | 181460 (90730) | 1004 | 0.09981 | 0.09073 | child accepted | - |
| main/S-B bind (chained on unconfirmed S-A) | `f6c412c7dd2a18a48fb1980cd71059c26a993595df577bca446eb0d94e84bd48` | 1 | 45365 | 59135 | 181460 (90730) | 5 | 0.09981 | 0.09073 | 648762440 | 3 |
| rotation g2->g3 sweeping the A2 funding deposit | `dbb031e8e7f2f2de47bc45c1cb31c78d2f7b7467600d4f5e738de4f1fb745352` | 2 | 74126 | 88396 | 296504 (148252) | 0 | 0.16308 | 0.14825 | 648762943 | 389 |
| rotation g3->g4 | `a56412bd956a54209c8dded66d69d4a4008d93bc62feb2f8da686b73ad4cf55d` | 1 | 45365 | 59135 | 181460 (90730) | 4 | 0.09981 | 0.09073 | 648763611 | 8 |
| payment g4->g5 | `12268a18dc33a9eab4d3e7ffd15081cc7ccff93d4fbc63dea8fea1a4bec8e69f` | 1 | 45417 | 59547 | 181668 (90834) | 3447 | 0.09992 | 0.09083 | 648763701 | 26 |
| sweep: one late deposit at A2 | `8cae5a257ef93e91b82ea89b6a8cc027934231dc59f9008ae922f07ce9c89643` | 2 | 74126 | 88396 | 296504 (148252) | 0 | 0.16308 | 0.14825 | 648763988 | 2 |
| sweep: genuine member of a conflicting pair | `11d7a69ee520ccb5fbbe157f245b3e69be717f7cad3ac1514c7ec85b6900f6e7` | 2 | 74126 | 88396 | 296504 (148252) | 0 | 0.16308 | 0.14825 | 648764712 | 25 |
| sweep: four deposits from generations A2..A5 | `8471ffe5de3cac4461b0c2b7e83de1716ab1ec5512147f62869736351968f060` | 5 | 160409 | 176279 | 641636 (320818) | 0 | 0.35290 | 0.32082 | 648765196 | 209 |
| second/S-A genesis | `6402bf43f3462aed47ba885fc47ff0e2dbbf4ebc383eb29f37833d9cf4551e74` | 1 | 45365 | 59135 | 181460 (90730) | 1510 | 0.09981 | 0.09073 | child accepted | - |
| second/S-B bind (chained on unconfirmed S-A) | `13885ff1f7609ea8e7f54bd781bf6b739e9609156c2ca883a1ee46709d78b0d8` | 1 | 45365 | 59135 | 181460 (90730) | 10 | 0.09981 | 0.09073 | 648766969 | 8 |
| lineage 2: payment g2->g3 | `738ff180a4edee076cf8efde6f1f44edcefb5e921a067e9988fa5711f6bb7657` | 1 | 45417 | 59547 | 181668 (90834) | 3708 | 0.09992 | 0.09083 | 648767460 | 17 |
| lineage 2: sweep of 7 deposits (maximum) | `457036282ce474720aaa8870448815a563e513e0fd5f55c732ddf1e5b19271f6` | 8 | 246692 | 264162 | 986768 (493384) | 0 | 0.50000 | 0.49338 | 648767958 | 2 |
| lineage 2: sweep of the eighth deposit | `72594236736f08785a54ef622d95f4fbcdaf77aac6f0ab4c4ea63acf129130e9` | 2 | 74126 | 88396 | 296504 (148252) | 0 | 0.16308 | 0.14825 | 648768589 | 45 |
| sacrifice101/S-A genesis | `42da3cc413d7ffb98fc90a2af84b7e451ddef7d4e04055907074830d1ae7f4ff` | 1 | 45365 | 59135 | 181460 (90730) | 16050 | 0.09981 | 0.09073 | child accepted | - |
| sacrifice101/S-B bind (chained on unconfirmed S-A) | `b11266da0b46e82fbe291dbd65c3ab298a36c72d92ad26b401564058bc133ac6` | 1 | 45365 | 59135 | 181460 (90730) | 1167 | 0.09981 | 0.09073 | 648769633 | 168 |
| sacrifice102/S-A genesis | `fa8075f389c27c00746d7c762d1fbb2173fb8f51fe10b8883261ae0f098f050e` | 1 | 45365 | 59135 | 181460 (90730) | 16050 | 0.09981 | 0.09073 | child accepted | - |
| sacrifice102/S-B bind (chained on unconfirmed S-A) | `fb988f35515829e525fd3981639bd8f08dc54b6867527eae23804f94e3a2c589` | 1 | 45365 | 59135 | 181460 (90730) | 1167 | 0.09981 | 0.09073 | 648770528 | 3 |
| sacrifice103/S-A genesis | `c3a46bd2e826f39fbb1ca0baa04133f0b8b6faae5d2eb5d918792282ab16042f` | 1 | 45365 | 59135 | 181460 (90730) | 16050 | 0.09981 | 0.09073 | child accepted | - |
| sacrifice103/S-B bind (chained on unconfirmed S-A) | `52f80690229ecbb566a2fb1ae12c0a33327d59a3092ca5087637495b1c94cfdb` | 1 | 45365 | 59135 | 181460 (90730) | 1167 | 0.09981 | 0.09073 | 648771205 | 11 |
| sacrifice104/S-A genesis | `7d6611afc2f5027ce003d9d532511a1230e1462104b4dcbe9f80d6a9ec9c4e0c` | 1 | 45365 | 59135 | 181460 (90730) | 16050 | 0.09981 | 0.09073 | child accepted | - |
| sacrifice104/S-B bind (chained on unconfirmed S-A) | `a7e5696b00c5bb15e66d2d57868f0dc1712479d6def8df8d105f2f77923f12e7` | 1 | 45365 | 59135 | 181460 (90730) | 1167 | 0.09981 | 0.09073 | 648771471 | 12 |
| lineage 2: payment g5->g6 | `7495e7e1186bd9adc36d378a20a6ea37890f2d66b9b26135be6c9960a08a0d54` | 1 | 45417 | 59547 | 181668 (90834) | 3579 | 0.09992 | 0.09083 | 648773512 | 23 |

## Funding transactions (funder P2PK, accepted)

- main A0: `a9316c9d7916b979a721492544cde894108336632db46e2754ee12e9efa24a3c` fee 0.00226
- deposits funding A2: `b12e581433fd091eb6a015825745460ff16473338f47b949066230a37f1954d5` fee 0.00226
- deposits late A2: `c5be2fc030f164c0ff1f41c5af4c41682159f764d8933e280d017d8e154b50dd` fee 0.00226
- deposits conflict: `f63fe81e5136e58441237c67bca6b890f2ac5cb554c841033918961749288bc0` fee 0.00396
- deposits generations A2..A5: `877b8e34898bafac14e2ddab0dfdc771d4ec9a3d5b42786954ad28fc0eedaf53` fee 0.00365
- deposits max sweep: `abefbf8faf0f06924fef0204ecfca980bdab9193cf5165c589177b0b64aa2fee` fee 0.00552
- second A0: `b4624486c09bcbf47985608c14cb334bcb3d9a89de5ca41d32da19f34c6c3559` fee 0.00226
- deposits lineage 2 max sweep: `35353980de7139ef5460660439b18a0c7063f5f9d0fcdb6cb1f714fd603ac2f9` fee 0.00675
- deposits unbound A1 (account 2): `c6c973d3ea788866111bf6cb73984835007e43bacd30993c22b6cf92ee5008df` fee 0.00226
- deposits unbound A1 (account 2): `25531f3089a742fa2a2437e1a5a8709cca6fdf582cea442441170a3f04e7a096` fee 0.00226
- sacrifice101 A0: `86ef1ae05d8e7b1bc40573c700e9426a9c2b4c8a7fb73b848d33f59d891f9e5b` fee 0.00226
- sacrifice102 A0: `82f80245555ce7ada43d7e60bb226f8d1654e3daf758401068629504a5d42e26` fee 0.00226
- sacrifice103 A0: `5ccd3d8e407f14b639c74cbb804922b52bec56f6784c137d51c53e8ef005f1f5` fee 0.00226
- sacrifice104 A0: `4a94173a4c893686d8ad17ecaf7ee290eeabd00fb6b5694b3c1721ce97cea6ba` fee 0.00226
- sacrifice105 A0: `cba3c0297bd0367d626ebbfea7c272a3af162f458b2a37d5dd175d191519914f` fee 0.00226

## Rejected transactions (node verdict, verbatim reason)

| test | local per-input verdict | node category | node reason |
|---|---|---|---|
| bootstrap without genesis covenant (A31a) | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction b63f89a0509a86f2c904ca4be3d7728fba9d1003655e48c085891637e8cae255: failed to verify the signature script: script units exceeded the amount committed in the input: used=57398, limit=9999 |
| genesis claiming a wrong covenant id (A31b) | ['covenant rules: input #0 and outputs with covenant id abababababababababababababababababababababababababababababababab do not correspond to the expected genesis hashing'] | consensus (covenant / in-isolation) | Rejected transaction 347d9537b3dac978554707c43412598e755d4fd24bf657ff59416125dd46adda: covenants error: input #0 and outputs with covenant id abababababababababababababababababababababababababababababababab do not corres |
| bootstrap without genesis covenant (A31a) | ['fail'] | script (contract rule) | Rejected transaction b63f89a0509a86f2c904ca4be3d7728fba9d1003655e48c085891637e8cae255: failed to verify the signature script: script ran, but verification failed |
| covenant binding in a version-0 transaction | ['fail'] | consensus (covenant / in-isolation) | Rejected transaction 51f19ae69cd28f064c9720f8b066dbc64e243388ad0d80f47f96ac007c2eca1d: transaction output #0 has covenant field but transaction version is 0 |
| S-B binding a foreign lineage (A30) | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 40f830170bb89f9ebf3e55ef03fb84e706d6a8d0709e0cbeb4c96cacb34bd510: failed to verify the signature script: script units exceeded the amount committed in the input: used=103395, limit=89999 |
| S-B binding a zero lineage (A30) | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 535473663f8359c5dd49686897229a556fffc96bed7cf0ba8b79535ea9a77ffa: failed to verify the signature script: script units exceeded the amount committed in the input: used=103395, limit=89999 |
| deposit spent without the live vault (sweep entry at input 0) | ['fail'] | script (contract rule) | Rejected transaction a0b9ae5e4cdda72f41037153d6c486d6ae422f445b29b8bce6856a4e10116f23: failed to verify the signature script: script ran, but verification failed |
| live vault at input index 1 | ['fail', 'fail'] | script (contract rule) | Rejected transaction 5f66e0b9b25ac0976d686818c55b07e97a4fed96db7d48f0abd0f67ca0e8a200: failed to verify the signature script: script ran, but verification failed |
| continuation with a wrong covenant id | ['covenant rules: input #0 and outputs with covenant id abababababababababababababababababababababababababababababababab do not correspond to the expected genesis hashing', 'covenant rules: input #0 and outputs with covenant id abababababababababababababababababababababababababababababababab do not correspond to the expected genesis hashing'] | consensus (covenant / in-isolation) | Rejected transaction 3af9e3103042d2f6f380f1476baf1e0c39d8ab4785b1a788372e64dc98b745f1: covenants error: input #0 and outputs with covenant id abababababababababababababababababababababababababababababababab do not corres |
| authorizing input out of range | ['covenant rules: output #0 covenant authorizing input index 5 is out of bounds', 'covenant rules: output #0 covenant authorizing input index 5 is out of bounds'] | consensus (covenant / in-isolation) | Rejected transaction 30b495033ae9fc6b003d3945b9b284afdd1de672454dc627f7d1106d70cc277b: covenants error: output #0 covenant authorizing input index 5 is out of bounds |
| generation 2's published witness replayed on generation 3 | ['fail'] | script (contract rule) | Rejected transaction a56412bd956a54209c8dded66d69d4a4008d93bc62feb2f8da686b73ad4cf55d: failed to verify the signature script: script ran, but verification failed |
| successor redirected to an attacker address | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 5d021f2f0b5e81abe08d80b3d7a664795c848fb59915520266d4dfc0efb27551: failed to verify the signature script: script units exceeded the amount committed in the input: used=103427, limit=89999 |
| payment amount altered after signing | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction a782e1e373f00ce6b3ba23ef75ed7558c848b65a4d52a24e8dfe79f79acaf6c9: failed to verify the signature script: script units exceeded the amount committed in the input: used=103427, limit=89999 |
| payment script altered after signing | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 3bc5e761f3513203fdbcbdbbb0f635a0f2dbc8cdd151a311b5ea74cd6a439f8e: failed to verify the signature script: script units exceeded the amount committed in the input: used=103427, limit=89999 |
| continuation moved to output 1 | ['fail'] | script (contract rule) | Rejected transaction 1dcc5da1b99a7de104b3ba983cd108138e349b152762bd3dbbfc6f3c68110aba: failed to verify the signature script: script ran, but verification failed |
| rebroadcast of the logged g4 payment (already confirmed) | ['pass'] | UTXO (input missing/spent) | Rejected transaction 12268a18dc33a9eab4d3e7ffd15081cc7ccff93d4fbc63dea8fea1a4bec8e69f: transaction 12268a18dc33a9eab4d3e7ffd15081cc7ccff93d4fbc63dea8fea1a4bec8e69f was already accepted by the consensus |
| late deposit swept without the live vault | ['fail'] | script (contract rule) | Rejected transaction 742065be870de70f9dcc4687a9c645ecf575f5edd14bb387e23e25db3895afdc: failed to verify the signature script: script ran, but verification failed |
| double spend of a swept deposit | ['fail'] | UTXO (input missing/spent) | Rejected transaction 742065be870de70f9dcc4687a9c645ecf575f5edd14bb387e23e25db3895afdc: transaction 742065be870de70f9dcc4687a9c645ecf575f5edd14bb387e23e25db3895afdc is an orphan where orphan is disallowed |
| replay of the confirmed g5 sweep | ['pass', 'pass'] | UTXO (input missing/spent) | Rejected transaction 8cae5a257ef93e91b82ea89b6a8cc027934231dc59f9008ae922f07ce9c89643: transaction 8cae5a257ef93e91b82ea89b6a8cc027934231dc59f9008ae922f07ce9c89643 was already accepted by the consensus |
| conflicting sweep of the same live UTXO | ['fail', 'pass'] | UTXO (input missing/spent) | Rejected transaction c2c80aa54ab1ffeeeec3330df7471c140756e9a6e4ec1e883c5c6af5f95994c7: transaction c2c80aa54ab1ffeeeec3330df7471c140756e9a6e4ec1e883c5c6af5f95994c7 is an orphan where orphan is disallowed |
| sweep of 8 deposits | ['fail', 'pass', 'pass', 'pass', 'pass', 'pass', 'pass', 'pass', 'pass'] | mempool/consensus mass limit | Rejected transaction 15fd0a7946bad54c5307765ae3f04c26fb7569f1c4e675c76806143d703addf5: transaction transient (storage) mass of 1101812 is larger than max allowed size of 1000000 |
| S-B binding a foreign lineage (A30) [lineage 2, sufficient budget] | ['fail'] | script (contract rule) | Rejected transaction 2255f3b093f11db04384a5ff0e42fb760c7fe4c8c4354e7419371fb8cca2474e: failed to verify the signature script: script ran, but verification failed |
| S-B binding a zero lineage (A30) [lineage 2, sufficient budget] | ['fail'] | script (contract rule) | Rejected transaction e7ca67b70215ac81bcaff62072e49c52784dec9626d9594a0c769e6b737d4d0c: failed to verify the signature script: script ran, but verification failed |
| payment amount altered after signing [lineage 2, sufficient budget] | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 5de46660f98d9cab66294cbc32eace1bb72754ca67ec75b5fe6f0a75cc09d55d: failed to verify the signature script: script units exceeded the amount committed in the input: used=262349, limit=259999 |
| payment script altered after signing [lineage 2, sufficient budget] | ['fail'] | script: compute budget exhausted (harness budget, not the rule) | Rejected transaction 136e92a10533b018acb37077614578ff1354b21534c94d7c3104edb26fbcd694: failed to verify the signature script: script units exceeded the amount committed in the input: used=262362, limit=259999 |
| successor redirected to an attacker address [lineage 2, sufficient budget] | ['fail'] | script (contract rule) | Rejected transaction d8233419f7eae2a21c226cfa62d2263540542049664f0bb519c11e555ce12338: failed to verify the signature script: script ran, but verification failed |
| sweep of a deposit at unbound A1 | ['fail', 'pass', 'fail'] | UTXO (input missing/spent) | Rejected transaction 12acf53e2e004e6ff71468f4fe87126f6df13a601820b21bf78588ecafa1601b: transaction 12acf53e2e004e6ff71468f4fe87126f6df13a601820b21bf78588ecafa1601b is an orphan where orphan is disallowed |
| fork: two outputs continue C (owner-signed) | ['fail'] | script (contract rule) | Rejected transaction 8bc6757414debc8d56662b25876c6deab8e1702b2e9bcdfe7d6efc14675aab1e: failed to verify the signature script: script ran, but verification failed |
| genesis covenant on the payment output (owner-signed) | ['fail'] | script (contract rule) | Rejected transaction b1a64763e817a835d3fd45e3eee2f1d238632b0bf9f61d188d9c02e05b998fa0: failed to verify the signature script: script ran, but verification failed |
| successor to a foreign root (owner-signed) | ['fail'] | script (contract rule) | Rejected transaction bc44abdbe2f69f6c45c66cd4aa314932b32885718d3014aa412f5eff2c220d11: failed to verify the signature script: script ran, but verification failed |
| fee above MAX_FEE (owner-signed) | ['fail'] | script (contract rule) | Rejected transaction 2a3fce1c50225cf09ca6f712a011e799ad187023f2ba2a3bbd532cb17ba8ea42: failed to verify the signature script: script ran, but verification failed |
| bootstrap without genesis covenant (owner-signed, A31a) | ['fail'] | script (contract rule) | Rejected transaction e4a2c61742994fd15696ed1ba94726912743f7632664441ef0a5aa5d1e021537: failed to verify the signature script: script ran, but verification failed |
| payment amount altered after signing [lineage 2, 2M-unit budget] | ['fail'] | script (contract rule) | Rejected transaction 45ccbae8b36cede8264d514ff61a0d7366bf13be25df087638fde791c892b3e1: failed to verify the signature script: script ran, but verification failed |
| payment script altered after signing [lineage 2, 2M-unit budget] | ['fail'] | script (contract rule) | Rejected transaction 0f5ea86a5471f91b9d8703a00144b653f7b19adb0a488274ea9af88da6eb35a4: failed to verify the signature script: script ran, but verification failed |
| sweep of a deposit at unbound A1 (all inputs unspent) | ['fail', 'fail'] | script (contract rule) | Rejected transaction f2c9621cd27c5b749a9b4c1ce7e0660e35605e446f2b80d2f58403672a1b1e46: failed to verify the signature script: script ran, but verification failed |

Adversarial transactions accepted by the node: none.
