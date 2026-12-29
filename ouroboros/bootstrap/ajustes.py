# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Painel de ajuste: os numeros do jogo mexidos com o jogo aberto, e salvos no JSON.

Tres pecas, da mais simples para a mais completa:

* `Ajustes` -- o registro. Cada numero tem nome, limites e passo; o jogo le o valor por nome
  e o registro salva/carrega o JSON. Nao conhece pygame, renderer nem input: testavel sem
  janela.
* `PainelAjustes` -- a lista na tela, por cima do jogo (o estilo do `ProfileOverlay`): uma
  tecla abre, cima/baixo escolhe, esquerda/direita muda, outra tecla salva. O jogo segue
  rodando por baixo: bom para sentir a mudanca na hora.
* `CenaAjustes` -- o mesmo painel numa `IScene` de desenvolvedor: empilhada no `GameLoop`, o
  jogo para (a cena de baixo so e desenhada) e as setas ficam livres para o painel.

Uso:

    ajustes = Ajustes(recursos("data/ajustes.json"))
    ajustes.registrar("dano", 0, 100, passo=1, valor=10)
    ajustes.registrar("jogador.velocidade", 0.0, 600.0, passo=10.0, valor=180.0)
    ajustes.carregar()                  # o que estiver no arquivo vence o `valor` do codigo
    dano = ajustes["dano"]              # leia onde for usar (ou guarde no `ao_mudar`)

    if disponivel():                    # so rodando do codigo, nunca no executavel
        painel = PainelAjustes(ajustes, game_loop.input_provider)
        # a cada quadro, na camada de UI: painel.update(dt); painel.draw(renderer)

Nome com ponto vira secao no JSON: `"jogador.velocidade"` grava `{"jogador": {"velocidade":
180.0}}`. Salvar mexe so nos numeros registrados e mantem o resto do arquivo (comentarios
em `_nota`, listas, textos) como estava; a escrita e atomica, como a do `SaveFile`.

Com o `LiveData`, o arquivo editado a mao tambem volta para o jogo:
`ajustes.vigiar(live_data)`.

As acoes do painel sao nomes de acao como quaisquer outros: o jogo poe no JSON de bindings
(`BINDINGS_SUGERIDOS` tem as teclas de sempre). Sem a acao no arquivo, a tecla so nao faz nada.

Nada disto roda dentro de `World.step`: mudar um valor chama o `ao_mudar` (que pode alocar a
vontade) so quando uma tecla e apertada, e o painel refaz o texto das linhas so quando algo
muda; entre uma mudanca e outra, `draw` so redesenha as mesmas strings.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

from ouroboros.bootstrap.resources import is_frozen
from ouroboros.bootstrap.save_file import SaveFile
from ouroboros.bootstrap.scene import IScene
from ouroboros.core.world import World
from ouroboros.interfaces.input_provider import IInputProvider
from ouroboros.interfaces.renderer import IRenderer

ACOES: Dict[str, str] = {
    "abrir": "ajustes_abrir",
    "anterior": "ajustes_cima",
    "proximo": "ajustes_baixo",
    "menos": "ajustes_menos",
    "mais": "ajustes_mais",
    "salvar": "ajustes_salvar",
}
"""Papel no painel -> nome da acao no JSON de bindings. Passe outro dict ao painel para usar
os nomes que o jogo ja tem."""

BINDINGS_SUGERIDOS: Dict[str, str] = {
    "ajustes_abrir": "KEY_F1",
    "ajustes_cima": "KEY_UP",
    "ajustes_baixo": "KEY_DOWN",
    "ajustes_menos": "KEY_LEFT",
    "ajustes_mais": "KEY_RIGHT",
    "ajustes_salvar": "KEY_F5",
}
"""As teclas de sempre, para copiar no JSON de bindings do jogo."""

_CASAS = 6  # arredonda os floats depois de cada passo: 0.1 + 0.2 fica 0.3, e voltar volta

_FUNDO = (0, 0, 0, 190)
_TEXTO = (235, 235, 235, 255)
_TEXTO_APAGADO = (235, 235, 235, 150)
_SELECAO = (70, 110, 200, 140)
_DICA = (235, 235, 235, 120)
_OK = (110, 210, 130, 230)
_ERRO = (235, 90, 80, 230)


def disponivel() -> bool:
    """O painel e de quem esta fazendo o jogo: rodando do codigo, sim; no executavel, nao."""
    return not is_frozen()


def _numero(valor: Any) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


class Ajuste:
    """Um numero ajustavel. Leia `valor`; mude pelo `Ajustes` (que limita e avisa)."""

    __slots__ = ("nome", "minimo", "maximo", "passo", "inteiro", "rotulo", "ao_mudar", "valor", "salvo")

    def __init__(self, nome: str, minimo, maximo, passo, valor, inteiro: bool, rotulo: str,
                 ao_mudar: Optional[Callable[["Ajuste"], None]]) -> None:
        self.nome = nome
        self.minimo = minimo
        self.maximo = maximo
        self.passo = passo
        self.inteiro = inteiro
        self.rotulo = rotulo
        self.ao_mudar = ao_mudar
        self.valor = valor
        self.salvo = valor
        """O valor do arquivo (o ultimo carregado ou salvo): `mudou` compara com ele."""

    @property
    def mudou(self) -> bool:
        """Mexido desde o ultimo carregar/salvar."""
        return self.valor != self.salvo

    def limitar(self, valor):
        """`valor` dentro dos limites e no tipo do ajuste (inteiro ou float)."""
        if self.inteiro:
            valor = int(round(valor))
        else:
            valor = round(float(valor), _CASAS)
        if self.minimo is not None and valor < self.minimo:
            valor = self.minimo
        if self.maximo is not None and valor > self.maximo:
            valor = self.maximo
        return valor

    def __repr__(self) -> str:
        return f"Ajuste({self.nome!r}, {self.valor!r}, [{self.minimo}, {self.maximo}], passo={self.passo})"


class Ajustes:
    """
    Os numeros ajustaveis do jogo, em ordem de registro, e o JSON onde moram.

    `caminho`: o arquivo padrao de `carregar`/`salvar` (pode ficar `None` e ir em cada
    chamada). `ao_mudar(ajuste)`: chamado depois de qualquer mudanca de valor, alem do
    `ao_mudar` de cada ajuste.
    """

    def __init__(self, caminho=None, *, ao_mudar: Optional[Callable[[Ajuste], None]] = None) -> None:
        self.caminho: Optional[Path] = None if caminho is None else Path(caminho)
        self.ao_mudar = ao_mudar
        self._ajustes: Dict[str, Ajuste] = {}
        self.versao = 0
        """Sobe a cada mudanca de valor (o painel refaz o texto quando ela muda)."""

    # ------------------------------------------------------------------ registro

    def registrar(self, nome: str, minimo, maximo, passo=1, *, valor=None, rotulo: Optional[str] = None,
                  ao_mudar: Optional[Callable[[Ajuste], None]] = None) -> Ajuste:
        """
        Registra um numero. `minimo`/`maximo` podem ser `None` (sem limite daquele lado).
        `valor`: o inicial (padrao: o minimo, ou o maximo, ou 0), limitado. O ajuste e
        inteiro se limites, passo e valor dados forem todos `int`; senao, float.

        `ao_mudar(ajuste)`: chamado quando o valor muda (`definir`, `mudar`, `carregar`).
        Nao e chamado aqui: o jogo ja tem o valor inicial em `ajuste.valor`.
        """
        if not nome or not isinstance(nome, str):
            raise ValueError(f"nome de ajuste invalido: {nome!r}")
        if nome in self._ajustes:
            raise ValueError(f"ajuste {nome!r} ja registrado")
        if not _numero(passo) or not passo > 0:
            raise ValueError(f"ajuste {nome!r}: passo deve ser um numero positivo, nao {passo!r}")
        for lado, limite in (("minimo", minimo), ("maximo", maximo)):
            if limite is not None and not _numero(limite):
                raise ValueError(f"ajuste {nome!r}: {lado} deve ser um numero ou None, nao {limite!r}")
        if minimo is not None and maximo is not None and minimo > maximo:
            raise ValueError(f"ajuste {nome!r}: minimo {minimo} maior que o maximo {maximo}")
        if valor is None:
            valor = minimo if minimo is not None else (maximo if maximo is not None else 0)
        elif not _numero(valor):
            raise ValueError(f"ajuste {nome!r}: valor deve ser um numero, nao {valor!r}")
        inteiro = all(isinstance(v, int) for v in (minimo, maximo, passo, valor) if v is not None)
        ajuste = Ajuste(nome, minimo, maximo, passo, valor, inteiro, rotulo or nome, ao_mudar)
        ajuste.valor = ajuste.salvo = ajuste.limitar(valor)
        self._ajustes[nome] = ajuste
        self.versao += 1
        return ajuste

    def __getitem__(self, nome: str):
        return self._ajustes[nome].valor

    def get(self, nome: str, padrao=None):
        ajuste = self._ajustes.get(nome)
        return padrao if ajuste is None else ajuste.valor

    def ajuste(self, nome: str) -> Ajuste:
        """O objeto do ajuste (limites, passo, rotulo)."""
        return self._ajustes[nome]

    def __contains__(self, nome: object) -> bool:
        return nome in self._ajustes

    def __len__(self) -> int:
        return len(self._ajustes)

    def __iter__(self) -> Iterator[Ajuste]:
        return iter(self._ajustes.values())

    def nomes(self) -> Tuple[str, ...]:
        return tuple(self._ajustes)

    @property
    def mudados(self) -> Tuple[Ajuste, ...]:
        """Os ajustes mexidos desde o ultimo carregar/salvar."""
        return tuple(a for a in self._ajustes.values() if a.mudou)

    # ------------------------------------------------------------------ mudar

    def definir(self, nome: str, valor):
        """Poe `valor` (limitado) e avisa se mudou. Devolve o valor que ficou."""
        ajuste = self._ajustes[nome]
        if not _numero(valor):
            raise ValueError(f"ajuste {nome!r}: valor deve ser um numero, nao {valor!r}")
        novo = ajuste.limitar(valor)
        if novo != ajuste.valor:
            ajuste.valor = novo
            self.versao += 1
            if ajuste.ao_mudar is not None:
                ajuste.ao_mudar(ajuste)
            if self.ao_mudar is not None:
                self.ao_mudar(ajuste)
        return ajuste.valor

    def mudar(self, nome: str, passos: int = 1):
        """Anda `passos` passos (negativo desce), sem sair dos limites. Devolve o valor."""
        ajuste = self._ajustes[nome]
        return self.definir(nome, ajuste.valor + passos * ajuste.passo)

    def voltar(self, nome: Optional[str] = None) -> None:
        """Volta ao valor do arquivo um ajuste (ou todos, sem `nome`)."""
        alvos = self._ajustes.values() if nome is None else (self._ajustes[nome],)
        for ajuste in tuple(alvos):
            self.definir(ajuste.nome, ajuste.salvo)

    # ------------------------------------------------------------------ JSON

    def para_dict(self, apenas_mudados: bool = False) -> dict:
        """Os valores no formato do arquivo (nome com ponto vira secao)."""
        dados: dict = {}
        for ajuste in self._ajustes.values():
            if apenas_mudados and not ajuste.mudou:
                continue
            *secoes, chave = ajuste.nome.split(".")
            alvo = dados
            for secao in secoes:
                alvo = alvo.setdefault(secao, {})
            alvo[chave] = ajuste.valor
        return dados

    def carregar_dict(self, dados: Any) -> int:
        """Aplica os numeros de `dados` (o JSON ja lido) aos ajustes registrados e marca como
        salvos. Chave desconhecida, texto, lista e secao ausente sao ignorados; numero fora
        dos limites e limitado. Devolve quantos ajustes acharam valor. Serve de callback do
        `LiveData`."""
        if not isinstance(dados, Mapping):
            return 0
        achados = 0
        for ajuste in tuple(self._ajustes.values()):
            valor = _buscar(dados, ajuste.nome)
            if not _numero(valor):
                continue
            achados += 1
            self.definir(ajuste.nome, valor)
            ajuste.salvo = ajuste.valor
        self.versao += 1
        return achados

    def carregar(self, caminho=None) -> bool:
        """Le o JSON e aplica (`carregar_dict`). Nunca levanta: arquivo ausente ou com erro
        devolve `False` e deixa os valores como estao."""
        destino = self._caminho(caminho)
        try:
            dados = json.loads(destino.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(dados, Mapping):
            return False
        self.carregar_dict(dados)
        return True

    def salvar(self, caminho=None) -> bool:
        """Grava os valores no JSON, de forma atomica, mantendo o resto do arquivo. Devolve
        se conseguiu (nunca levanta). Um arquivo que existe mas nao le (JSON quebrado, raiz
        que nao e objeto) nao e sobrescrito: devolve `False` e o erro continua para ser
        consertado a mao."""
        destino = self._caminho(caminho)
        dados: Any = {}
        if destino.exists():
            try:
                dados = json.loads(destino.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False
            if not isinstance(dados, dict):
                return False
        for ajuste in self._ajustes.values():
            *secoes, chave = ajuste.nome.split(".")
            alvo = dados
            for secao in secoes:
                filho = alvo.get(secao)
                if not isinstance(filho, dict):
                    filho = alvo[secao] = {}
                alvo = filho
            alvo[chave] = ajuste.valor
        if not SaveFile(destino).write(dados):
            return False
        for ajuste in self._ajustes.values():
            ajuste.salvo = ajuste.valor
        self.versao += 1
        return True

    def vigiar(self, live_data, caminho=None) -> None:
        """Recarrega quando o arquivo muda em disco (`LiveData.watch`). Ja carrega agora."""
        live_data.watch(self._caminho(caminho), self.carregar_dict)

    def _caminho(self, caminho) -> Path:
        if caminho is not None:
            return Path(caminho)
        if self.caminho is None:
            raise ValueError("Ajustes sem caminho: passe um na criacao ou na chamada")
        return self.caminho


def _buscar(dados: Mapping, nome: str) -> Any:
    alvo: Any = dados
    for parte in nome.split("."):
        if not isinstance(alvo, Mapping) or parte not in alvo:
            return None
        alvo = alvo[parte]
    return alvo


def _formatar(valor, inteiro: bool) -> str:
    return str(valor) if inteiro else f"{valor:g}"


def _tecla(acao: str) -> str:
    """A tecla sugerida da acao (`"KEY_F5"` -> `"F5"`), ou o proprio nome da acao."""
    codigo = BINDINGS_SUGERIDOS.get(acao)
    return codigo[4:] if codigo else acao


class PainelAjustes:
    """
    A lista de ajustes na tela. Comeca escondido; a acao `abrir` mostra e esconde.

    A cada quadro (fora dos sistemas): `update(dt)` le as teclas e `draw(renderer)` desenha.
    `acoes`: papel -> nome da acao (padrao `ACOES`). `linhas`: quantas cabem; a lista rola
    para manter a escolhida a vista.
    """

    def __init__(self, ajustes: Ajustes, input_provider: IInputProvider, *, acoes: Optional[Mapping[str, str]] = None,
                 titulo: str = "ajustes", linhas: int = 12, width: float = 340.0, line_height: float = 18.0,
                 text_size: int = 14) -> None:
        self.ajustes = ajustes
        self.input = input_provider
        papeis = dict(ACOES)
        papeis.update(acoes or {})
        self._acoes = papeis
        self.titulo = titulo
        self.linhas_visiveis = max(1, int(linhas))
        self.width = float(width)
        self.line_height = float(line_height)
        self.text_size = int(text_size)
        self.visible = False
        self.indice = 0
        self.aviso = ""
        """"salvo" ou o erro do ultimo salvar; some depois de `_t_aviso` segundos."""
        self._t_aviso = 0.0
        self._aviso_ok = True
        self._versao_montada = -1
        self._indice_montado = -1
        self._topo = 0
        self.lines: List[Tuple[str, str, bool]] = []  # (rotulo com marca, valor, escolhida)
        self._dica = ""

    def toggle(self) -> None:
        self.visible = not self.visible

    @property
    def atual(self) -> Optional[Ajuste]:
        if not len(self.ajustes):
            return None
        return self.ajustes.ajuste(self.ajustes.nomes()[self.indice % len(self.ajustes)])

    def escolher(self, passo: int) -> None:
        n = len(self.ajustes)
        if n:
            self.indice = (self.indice + passo) % n

    def salvar(self) -> bool:
        ok = self.ajustes.salvar()
        caminho = self.ajustes.caminho
        nome = caminho.name if caminho is not None else "arquivo"
        self.aviso = f"salvo em {nome}" if ok else f"nao salvou {nome}"
        self._aviso_ok = ok
        self._t_aviso = 1.5
        return ok

    def update(self, dt: float) -> None:
        """Le as teclas: `abrir` sempre; o resto so com o painel aberto."""
        entrada, acoes = self.input, self._acoes
        if self._t_aviso > 0.0:
            self._t_aviso = max(0.0, self._t_aviso - dt)
            if self._t_aviso == 0.0:
                self.aviso = ""
        if entrada.is_action_pressed(acoes["abrir"]):
            self.toggle()
        if not self.visible or not len(self.ajustes):
            return
        if entrada.is_action_pressed(acoes["anterior"]):
            self.escolher(-1)
        if entrada.is_action_pressed(acoes["proximo"]):
            self.escolher(1)
        passos = 0
        if entrada.is_action_pressed(acoes["menos"]):
            passos -= 1
        if entrada.is_action_pressed(acoes["mais"]):
            passos += 1
        if passos:
            self.ajustes.mudar(self.atual.nome, passos)
        if entrada.is_action_pressed(acoes["salvar"]):
            self.salvar()

    def refresh(self) -> None:
        """Refaz o texto das linhas (o `draw` chama sozinho quando algo mudou)."""
        n = len(self.ajustes)
        k = self.linhas_visiveis
        self.indice = self.indice % n if n else 0
        self._topo = min(max(0, self.indice - k // 2), max(0, n - k))
        linhas = []
        for i, ajuste in enumerate(tuple(self.ajustes)[self._topo:self._topo + k], start=self._topo):
            marca = "*" if ajuste.mudou else " "
            linhas.append((f"{marca} {ajuste.rotulo}", _formatar(ajuste.valor, ajuste.inteiro), i == self.indice))
        self.lines = linhas
        a = self._acoes
        self._dica = (f"{_tecla(a['anterior'])}/{_tecla(a['proximo'])} escolhe  "
                      f"{_tecla(a['menos'])}/{_tecla(a['mais'])} muda  "
                      f"{_tecla(a['salvar'])} salva  {_tecla(a['abrir'])} fecha")
        self._versao_montada = self.ajustes.versao
        self._indice_montado = self.indice

    def draw(self, renderer: IRenderer, x: float = 8.0, y: float = 8.0) -> None:
        if not self.visible:
            return
        if self._versao_montada != self.ajustes.versao or self._indice_montado != self.indice:
            self.refresh()
        lh = self.line_height
        alto = lh * (len(self.lines) + 3) + 8
        renderer.draw_ui_rect(x, y, self.width, alto, _FUNDO)
        renderer.draw_text(x + 8, y + 4, self.titulo, self.text_size, _TEXTO)
        cy = y + 4 + lh
        if not self.lines:
            renderer.draw_text(x + 8, cy, "(nenhum ajuste registrado)", self.text_size - 2, _TEXTO_APAGADO)
        for rotulo, valor, escolhida in self.lines:
            if escolhida:
                renderer.draw_ui_rect(x + 4, cy - 1, self.width - 8, lh, _SELECAO)
            cor = _TEXTO if escolhida else _TEXTO_APAGADO
            renderer.draw_text(x + 8, cy, rotulo, self.text_size - 2, cor)
            renderer.draw_text(x + self.width - 8, cy, valor, self.text_size - 2, cor, anchor="topright")
            cy += lh
        cy = y + 4 + lh * (max(1, len(self.lines)) + 1)
        renderer.draw_text(x + 8, cy, self._dica, self.text_size - 3, _DICA)
        if self.aviso:
            renderer.draw_text(x + 8, cy + lh, self.aviso, self.text_size - 3, _OK if self._aviso_ok else _ERRO)


class CenaAjustes(IScene):
    """
    O painel como cena de desenvolvedor. Empilhe com `game_loop.push_scene(cena)`: o painel
    abre, o jogo para (a `fundo`, se dada, e so desenhada por baixo) e a acao `abrir` fecha e
    chama `ao_fechar` (tipicamente `game_loop.pop_scene`).

        cena = CenaAjustes(ajustes, game_loop.input_provider, ao_fechar=game_loop.pop_scene,
                           fundo=cena_do_jogo)
        # numa tecla de desenvolvedor, dentro da cena do jogo:
        if disponivel() and entrada.is_action_pressed("ajustes_abrir"):
            game_loop.push_scene(cena)
    """

    def __init__(self, ajustes: Ajustes, input_provider: IInputProvider, *, ao_fechar: Callable[[], Any],
                 fundo: Optional[IScene] = None, painel: Optional[PainelAjustes] = None, **opcoes_do_painel) -> None:
        self.painel = painel if painel is not None else PainelAjustes(ajustes, input_provider, **opcoes_do_painel)
        self.ao_fechar = ao_fechar
        self.fundo = fundo

    def on_enter(self, world: World, renderer: IRenderer) -> None:
        self.painel.visible = True

    def update(self, world: World, delta_time: float) -> None:
        self.painel.update(delta_time)
        if not self.painel.visible:
            self.ao_fechar()

    def render(self, world: World, renderer: IRenderer) -> None:
        if self.fundo is not None:
            self.fundo.render(world, renderer)
        self.painel.draw(renderer)
