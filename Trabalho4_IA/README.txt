INF 1771 - INTELIGÊNCIA ARTIFICIAL

Gabriel Kwasinski de Sá Earp - 2211325
Yuri Trindade de Souza       - 2321168
Victor Sequerra Feldman      - 2410943

Nossa estratégia é coletar tesouros em loop ("farmar"), coletando-os uma vez
e depois retornando ao mesmo local quando eles forem regenerados pelo sistema.
A estratégia é baseada em três princípios:

* Evite poços: entre apenas em casas comprovadas seguras.

* Pacifismo: evite confrontos o máximo possível e foque em
             coletar tesouros. Atire apenas se encurralado.

* Inatividade como default: movimentar-se custa energia. Se
              nada houver que valha a pena ser feito, fique
              parado.

Nós implementamos o Bot como uma máquina de estados, com seis estados:

* COLLECT  - coletar um item.
             Se a casa atual contiver um item, colete-o.

* EVADE    - sair da linha de tiro.
             Se o Bot for atingido por um tiro, e se:
             * não há inimigo visível: o inimigo provavelmente
             está ao lado; continue em frente.
             * há um inimigo a frente: vire para o lado e ande
             de uma a cinco casas.
             * o Bot for atingido novamente em menos de dez ciclos:
             inimigo a frente ou atrás; vire para o lado e ande
             de uma a cinco casas.

* FLEE     - fugir.
             Se o Bot avistar um inimigo, escolha uma casa para se
             esconder e vá para lá.
             Se o Bot for encurralado, atire.
             Ao avistar um inimigo, é registrada uma "zona de perigo"
             dentro da qual se assume que quaisquer tesouros foram pegos
             pelo inimigo.

* FARM     - visitar para coletar.
             Se há uma casa onde se sabe que há um item, visite-a.

* EXPLORE  - explorar.
             Visite a próxima casa segura e não-visitada.

* WAIT     - fique parado.
             Se não houver casas para explorar, fique parado
             para conservar energia.